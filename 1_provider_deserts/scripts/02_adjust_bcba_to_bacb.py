"""
Part 1 - Step 2: Check NPPES BCBA counts against the BACB, and adjust them.

Why: NPPES overcounts BCBAs (~111k records vs ~80k BACB-certified BCBAs in the
US). Records aren't removed when people stop practicing, and some technicians
use the behavior analyst code. The BACB registry is the accurate count, but it
only goes down to the state level. So we:
  1. drop NPPES "BCBA" records whose credential says RBT/BCaBA and not BCBA
  2. compare NPPES vs BACB for every state
  3. scale each county's NPPES BCBA count by its state's BACB / NPPES ratio,
     so county counts add up to the BACB state total. NPPES then only decides
     WHERE within a state the BCBAs are, not how many there are.

Inputs:
  data/clean/providers_clean.csv            from 01_build_county_counts.py
  data/clean/county_provider_counts.csv     from 01_build_county_counts.py
  data/raw/bacb_state_bcba_2026.csv         BACB region-specific certificant
                                            data (BCBA column), copied by hand from
                                            https://services.bacb.com/o.php?page=101134

Outputs (data/clean/):
  bcba_state_check.csv          one row per state: NPPES vs BACB
  county_bcba_adjusted.csv      one row per county: adjusted BCBA count + rate

Run from the project folder:
  python 1_provider_deserts/scripts/02_adjust_bcba_to_bacb.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
CLEAN = ROOT / "data" / "clean"
RAW = ROOT / "data" / "raw"

con = duckdb.connect()
con.execute(f"""
    CREATE TABLE providers AS
    SELECT * FROM read_csv('{CLEAN / 'providers_clean.csv'}', all_varchar = true)
""")
con.execute(f"""
    CREATE TABLE counties AS
    SELECT * FROM read_csv('{CLEAN / 'county_provider_counts.csv'}',
                           types = {{'county_fips': 'VARCHAR'}})
""")
con.execute(f"""
    CREATE TABLE bacb AS SELECT * FROM read_csv('{RAW / 'bacb_state_bcba_2026.csv'}')
""")

# State abbreviation -> name, taken from the county file + providers file.
# (providers use 'AL', counties use 'Alabama'; the county FIPS links them.)
# A few providers list a state that differs from their ZIP's county (border
# ZIPs, typos), so take the MOST COMMON name per abbreviation: one row each.
con.execute("""
    CREATE TABLE state_names AS
    SELECT p.state AS state_abbr, mode(c.state_name) AS state_name
    FROM providers p JOIN counties c USING (county_fips)
    GROUP BY p.state
""")
# Connecticut isn't in the county file, so add it by hand.
con.execute("INSERT INTO state_names VALUES ('CT', 'Connecticut')")

# ---------------------------------------------------- 1. Clean BCBA records
# Normalise the credential (uppercase, letters only) and drop records that
# clearly aren't BCBAs: they list RBT or BCaBA and do not list BCBA.
con.execute("""
    CREATE TABLE bcba AS
    SELECT *, upper(regexp_replace(coalesce(credential, ''), '[^A-Za-z]', '', 'g')) AS cred
    FROM providers WHERE taxonomy_code = '103K00000X'
""")
before = con.execute("SELECT count(*) FROM bcba").fetchone()[0]
con.execute("""
    DELETE FROM bcba
    WHERE (cred LIKE '%RBT%' OR cred LIKE '%BCABA%')
      AND replace(cred, 'BCABA', '') NOT LIKE '%BCBA%'
""")
after = con.execute("SELECT count(*) FROM bcba").fetchone()[0]

# ---------------------------------------------------- 2. State comparison
con.execute("""
    CREATE TABLE state_check AS
    SELECT
        b.state_name,
        coalesce(n.nppes_bcba, 0)                         AS nppes_bcba,
        b.bacb_bcba,
        round(coalesce(n.nppes_bcba, 0) * 1.0 / b.bacb_bcba, 2) AS nppes_to_bacb_ratio
    FROM bacb b
    LEFT JOIN (
        SELECT s.state_name, count(*) AS nppes_bcba
        FROM bcba JOIN state_names s ON bcba.state = s.state_abbr
        GROUP BY 1
    ) n USING (state_name)
    ORDER BY nppes_to_bacb_ratio DESC
""")

# ------------------------------------------------- 3. Adjust county counts
# Count cleaned NPPES BCBAs per county, then scale to the BACB state total.
con.execute("""
    CREATE TABLE county_adj AS
    WITH nppes_county AS (
        SELECT county_fips, count(*) AS nppes_bcba_clean
        FROM bcba WHERE county_fips IS NOT NULL GROUP BY 1
    ),
    base AS (
        SELECT c.county_fips, c.state_name, c.county_name, c.rucc_2023,
               c.metro_rural, c.rurality, c.children_2024,
               coalesce(n.nppes_bcba_clean, 0) AS nppes_bcba_clean
        FROM counties c LEFT JOIN nppes_county n USING (county_fips)
    ),
    state_scale AS (
        -- ratio uses only BCBAs that landed in a county, so adjusted county
        -- counts add up exactly to the BACB state total
        SELECT base.state_name,
               bacb.bacb_bcba * 1.0 / nullif(sum(base.nppes_bcba_clean), 0) AS scale
        FROM base JOIN bacb USING (state_name)
        GROUP BY base.state_name, bacb.bacb_bcba
    )
    SELECT base.*,
           round(s.scale, 3)                                     AS state_scale_factor,
           round(base.nppes_bcba_clean * s.scale, 1)             AS bcba_adjusted,
           round(base.nppes_bcba_clean * s.scale * 10000.0 / base.children_2024, 2)
                                                                 AS bcba_adj_per_10k_children
    FROM base LEFT JOIN state_scale s USING (state_name)
    ORDER BY county_fips
""")

con.execute(f"COPY state_check TO '{CLEAN / 'bcba_state_check.csv'}' (HEADER)")
con.execute(f"COPY county_adj TO '{CLEAN / 'county_bcba_adjusted.csv'}' (HEADER)")

# ---------------------------------------------------------------- Report
print("=== Row counts (copy into notes.md) ===")
print(f"- NPPES BCBA-coded providers: {before:,}")
print(f"- Dropped (credential says RBT/BCaBA, not BCBA): {before - after:,}")
print(f"- NPPES BCBAs after cleaning: {after:,}")
tot = con.execute(
    "SELECT sum(nppes_bcba), sum(bacb_bcba) FROM state_check"
).fetchone()
print(f"- 50 states + DC: NPPES {tot[0]:,} vs BACB {tot[1]:,} "
      f"(NPPES is {tot[0] / tot[1]:.2f}x BACB)")
adj = con.execute(
    "SELECT round(sum(bcba_adjusted)), sum(children_2024) FROM county_adj"
).fetchone()
print(f"- Adjusted BCBAs in county table (CT excluded): {adj[0]:,.0f}")

print("\n=== States where NPPES is furthest from BACB ===")
df = con.execute("SELECT * FROM state_check").df()
print(df.head(5).to_string(index=False))
print("...")
print(df.tail(5).to_string(index=False))

print("\n=== MAIN RESULT (adjusted to BACB): BCBAs per 10,000 children ===")
print(con.execute("""
    SELECT metro_rural AS area,
           count(*)                                                    AS counties,
           round(sum(bcba_adjusted))                                   AS bcbas,
           round(sum(bcba_adjusted) * 10000.0 / sum(children_2024), 2) AS bcba_per_10k_children,
           round(median(bcba_adj_per_10k_children), 2)                 AS median_county_rate,
           count(*) FILTER (WHERE nppes_bcba_clean = 0)                AS counties_zero_bcba
    FROM county_adj GROUP BY 1 ORDER BY 1
""").df().to_string(index=False))

print(f"\nSaved: {CLEAN / 'bcba_state_check.csv'}")
print(f"Saved: {CLEAN / 'county_bcba_adjusted.csv'}")

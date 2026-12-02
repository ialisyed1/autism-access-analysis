"""
Part 1 - Step 1: Count autism-relevant providers per US county.

Inputs (data/raw/):
  npidata_autism_providers.csv   NPPES Nov 2026, pre-filtered to 9 taxonomy codes
  zcta_county_2020.txt           Census 2020 ZCTA -> county relationship file
  county_agesex_2024.csv         Census county population by age (cc-est2024-agesex-all)
  rucc_2023.csv                  USDA 2023 Rural-Urban Continuum Codes

Outputs (data/clean/):
  providers_clean.csv            one row per provider kept, with county
  county_provider_counts.csv     one row per county: counts, rates per 10k children,
                                 rural/urban label

Main measure: BCBAs (taxonomy 103K00000X) per 10,000 children.

Run from the project folder:
  python 1_provider_deserts/scripts/01_build_county_counts.py
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]  # scripts/ -> 1_provider_deserts/ -> project root
RAW = ROOT / "data" / "raw"
CLEAN = ROOT / "data" / "clean"
CLEAN.mkdir(parents=True, exist_ok=True)

NPPES = RAW / "npidata_autism_providers.csv"
ZCTA_COUNTY = RAW / "zcta_county_2020.txt"
COUNTY_POP = RAW / "county_agesex_2024.csv"
RUCC = RAW / "rucc_2023.csv"

# Taxonomy code -> (short label, group used in the analysis)
TAXONOMY = {
    "2080P0006X": ("Developmental-Behavioral Pediatrics", "diagnostic"),
    "2084P0804X": ("Child & Adolescent Psychiatry", "diagnostic"),
    "2084N0402X": ("Child Neurology", "diagnostic"),
    "103TC2200X": ("Clinical Child Psychologist", "diagnostic"),
    "103K00000X": ("Behavior Analyst (BCBA)", "aba"),
    "106E00000X": ("Assistant Behavior Analyst", "aba"),
    "106S00000X": ("Behavior Technician", "aba"),
    "235Z00000X": ("Speech-Language Pathologist", "therapy"),
    "225X00000X": ("Occupational Therapist", "therapy"),
}

# US states + DC only (drops territories and foreign addresses)
STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY"
).split()

con = duckdb.connect()
counts = {}  # step name -> row count, printed at the end for notes.md


def n(table):
    return con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


# ---------------------------------------------------------------- 1. Load NPPES
# all_varchar keeps ZIPs/NPIs as text (no lost leading zeros).
con.execute(f"""
    CREATE TABLE nppes AS
    SELECT * FROM read_csv('{NPPES}', header = true, all_varchar = true)
""")
counts["1. Rows in filtered NPPES file"] = n("nppes")

# ------------------------------------- 2. Find each provider's primary taxonomy
# NPPES has 15 taxonomy slots; exactly one should be flagged primary ('Y').
slots = " UNION ALL ".join(
    f"""SELECT NPI, "Healthcare Provider Taxonomy Code_{i}" AS code
        FROM nppes WHERE "Healthcare Provider Primary Taxonomy Switch_{i}" = 'Y'"""
    for i in range(1, 16)
)
con.execute(f"CREATE TABLE primary_tax AS {slots}")

codes_sql = ", ".join(f"'{c}'" for c in TAXONOMY)
labels_sql = " ".join(
    f"WHEN '{c}' THEN '{lab}'" for c, (lab, _) in TAXONOMY.items()
)
groups_sql = " ".join(
    f"WHEN '{c}' THEN '{grp}'" for c, (_, grp) in TAXONOMY.items()
)
states_sql = ", ".join(f"'{s}'" for s in STATES)

# ---------------------------------------------------- 3. Apply inclusion rules
con.execute(f"""
    CREATE TABLE providers AS
    SELECT
        n.NPI                                                          AS npi,
        p.code                                                         AS taxonomy_code,
        CASE p.code {labels_sql} END                                   AS provider_type,
        CASE p.code {groups_sql} END                                   AS provider_group,
        n."Provider Credential Text"                                   AS credential,
        n."Provider Business Practice Location Address City Name"      AS city,
        n."Provider Business Practice Location Address State Name"     AS state,
        left(n."Provider Business Practice Location Address Postal Code", 5) AS zip5
    FROM nppes n
    JOIN primary_tax p USING (NPI)
    WHERE n."Entity Type Code" = '1'                       -- individuals only
      AND n."NPI Deactivation Date" IS NULL                -- active NPIs only
      AND p.code IN ({codes_sql})                          -- primary specialty is one of ours
      AND n."Provider Business Practice Location Address State Name" IN ({states_sql})
""")
counts["2. Active individual providers, primary specialty in list, US address"] = n("providers")

# ----------------------------------------------------- 4. ZIP -> county lookup
# A ZIP can cross county lines; assign it to the county holding most of its land.
con.execute(f"""
    CREATE TABLE zip_county AS
    SELECT zip5, county_fips, county_name FROM (
        SELECT
            GEOID_ZCTA5_20   AS zip5,
            GEOID_COUNTY_20  AS county_fips,
            NAMELSAD_COUNTY_20 AS county_name,
            row_number() OVER (PARTITION BY GEOID_ZCTA5_20
                               ORDER BY CAST(AREALAND_PART AS BIGINT) DESC) AS rk
        FROM read_csv('{ZCTA_COUNTY}', delim = '|', header = true, all_varchar = true)
        WHERE GEOID_ZCTA5_20 IS NOT NULL AND GEOID_ZCTA5_20 <> ''
    ) WHERE rk = 1
""")

con.execute("""
    CREATE TABLE providers_geo AS
    SELECT p.*, z.county_fips, z.county_name
    FROM providers p LEFT JOIN zip_county z USING (zip5)
""")
unmatched = con.execute(
    "SELECT count(*) FROM providers_geo WHERE county_fips IS NULL"
).fetchone()[0]
counts["3. Providers whose ZIP did not match a county (dropped from county counts)"] = unmatched

# ----------------------------------------------------- 5. County population
con.execute(f"""
    CREATE TABLE county_pop AS
    SELECT
        lpad(STATE, 2, '0') || lpad(COUNTY, 3, '0') AS county_fips,
        STNAME  AS state_name,
        CTYNAME AS county_name,
        CAST(POPESTIMATE AS BIGINT) AS pop_2024,
        -- children = everyone under 18
        CAST(POPESTIMATE AS BIGINT) - CAST(AGE18PLUS_TOT AS BIGINT) AS children_2024
    FROM read_csv('{COUNTY_POP}', header = true, all_varchar = true, encoding = 'latin-1')
    WHERE SUMLEV = '050'                                   -- counties, not state totals
      AND YEAR = '6'                                       -- 6 = July 1, 2024 estimate
      -- Connecticut excluded: the 2020 ZIP file uses its old 8 counties but the
      -- 2024 population file uses its 9 new planning regions, so they can't be
      -- joined. Without this, CT would wrongly show zero providers.
      AND STNAME <> 'Connecticut'
""")
counts["4. Counties in population file (excluding Connecticut)"] = n("county_pop")

# ------------------------------------------------ 5b. Rural-urban codes (USDA)
# File is "long": one row per county per attribute. Keep the RUCC_2023 rows.
# Codes 1-3 = metro (urban); 4-9 = nonmetro (rural). Nonmetro codes 4/6/8 are
# next to a metro area, 5/7/9 are not (remote).
con.execute(f"""
    CREATE TABLE rucc AS
    SELECT
        FIPS AS county_fips,
        CAST(Value AS INTEGER) AS rucc_2023,
        CASE WHEN CAST(Value AS INTEGER) <= 3 THEN 'Metro' ELSE 'Rural' END AS metro_rural,
        CASE
            WHEN CAST(Value AS INTEGER) <= 3             THEN '1 Metro'
            WHEN CAST(Value AS INTEGER) IN (4, 6, 8)     THEN '2 Rural, next to metro'
            ELSE                                              '3 Rural, remote'
        END AS rurality
    FROM read_csv('{RUCC}', header = true, all_varchar = true)
    WHERE Attribute = 'RUCC_2023'
""")

# --------------------------------------------- 6. Count providers per county
# Start from the population file so counties with ZERO providers still appear.
con.execute("""
    CREATE TABLE county_counts AS
    WITH c AS (
        SELECT county_fips,
               count(*)                                         AS providers_total,
               count(*) FILTER (WHERE taxonomy_code = '103K00000X')  AS providers_bcba,
               count(*) FILTER (WHERE provider_group = 'diagnostic') AS providers_diagnostic,
               count(*) FILTER (WHERE provider_group = 'aba')         AS providers_aba,
               count(*) FILTER (WHERE provider_group = 'therapy')     AS providers_therapy
        FROM providers_geo WHERE county_fips IS NOT NULL
        GROUP BY county_fips
    )
    SELECT
        cp.county_fips, cp.state_name, cp.county_name,
        r.rucc_2023, r.metro_rural, r.rurality,
        cp.pop_2024, cp.children_2024,
        coalesce(c.providers_bcba, 0)       AS providers_bcba,
        coalesce(c.providers_total, 0)      AS providers_total,
        coalesce(c.providers_diagnostic, 0) AS providers_diagnostic,
        coalesce(c.providers_aba, 0)        AS providers_aba,
        coalesce(c.providers_therapy, 0)    AS providers_therapy,
        -- rates per 10,000 children (under 18)
        round(coalesce(c.providers_bcba, 0)       * 10000.0 / cp.children_2024, 2) AS bcba_per_10k_children,
        round(coalesce(c.providers_total, 0)      * 10000.0 / cp.children_2024, 2) AS total_per_10k_children,
        round(coalesce(c.providers_diagnostic, 0) * 10000.0 / cp.children_2024, 2) AS diagnostic_per_10k_children,
        round(coalesce(c.providers_aba, 0)        * 10000.0 / cp.children_2024, 2) AS aba_per_10k_children,
        round(coalesce(c.providers_therapy, 0)    * 10000.0 / cp.children_2024, 2) AS therapy_per_10k_children
    FROM county_pop cp
    LEFT JOIN c USING (county_fips)
    LEFT JOIN rucc r USING (county_fips)
    ORDER BY cp.county_fips
""")

# Providers in a county that isn't in the population file get lost in the join
# (mostly Connecticut, excluded above). Count them so the loss is visible.
lost = con.execute("""
    SELECT count(*) FROM providers_geo
    WHERE county_fips IS NOT NULL
      AND county_fips NOT IN (SELECT county_fips FROM county_pop)
""").fetchone()[0]
counts["5. Providers in counties missing from population file (dropped)"] = lost
counts["6. Providers counted in county table"] = con.execute(
    "SELECT sum(providers_total) FROM county_counts"
).fetchone()[0]
counts["7. Counties with no rural-urban code"] = con.execute(
    "SELECT count(*) FROM county_counts WHERE rucc_2023 IS NULL"
).fetchone()[0]

# ------------------------------------------------------------------ 7. Save
con.execute(f"COPY providers_geo TO '{CLEAN / 'providers_clean.csv'}' (HEADER)")
con.execute(f"COPY county_counts TO '{CLEAN / 'county_provider_counts.csv'}' (HEADER)")

# ---------------------------------------------------------------- 8. Report
print("\n=== Row counts (copy into notes.md) ===")
for step, value in counts.items():
    print(f"- {step}: {value:,}")

print("\n=== Providers by type ===")
print(con.execute("""
    SELECT provider_type, provider_group, count(*) AS n
    FROM providers GROUP BY ALL ORDER BY n DESC
""").df().to_string(index=False))

print("\n=== Counties with ZERO diagnostic providers ===")
print(con.execute("""
    SELECT count(*) AS counties, sum(children_2024) AS children_living_there
    FROM county_counts WHERE providers_diagnostic = 0
""").df().to_string(index=False))

print("\n=== 10 counties with the most children and zero diagnostic providers ===")
print(con.execute("""
    SELECT state_name, county_name, children_2024, providers_total
    FROM county_counts WHERE providers_diagnostic = 0
    ORDER BY children_2024 DESC LIMIT 10
""").df().to_string(index=False))

print("\n=== National rate per 10,000 children ===")
print(con.execute("""
    SELECT sum(children_2024) AS children,
           round(sum(providers_bcba)       * 10000.0 / sum(children_2024), 2) AS bcba,
           round(sum(providers_diagnostic) * 10000.0 / sum(children_2024), 2) AS diagnostic,
           round(sum(providers_aba)        * 10000.0 / sum(children_2024), 2) AS aba,
           round(sum(providers_therapy)    * 10000.0 / sum(children_2024), 2) AS therapy
    FROM county_counts
""").df().to_string(index=False))

# ------------------------------------------- 9. MAIN QUESTION: rural vs metro
# Pooled rate = all BCBAs in the group / all children in the group.
# Median county rate = the typical county (not pulled up by big cities).
RURAL_SQL = """
    SELECT {group_col} AS area,
           count(*)                                                  AS counties,
           sum(children_2024)                                        AS children,
           sum(providers_bcba)                                       AS bcbas,
           round(sum(providers_bcba) * 10000.0 / sum(children_2024), 2) AS bcba_per_10k_children,
           round(median(bcba_per_10k_children), 2)                   AS median_county_rate,
           count(*) FILTER (WHERE providers_bcba = 0)                AS counties_zero_bcba,
           round(100.0 * count(*) FILTER (WHERE providers_bcba = 0) / count(*), 1) AS pct_counties_zero_bcba,
           sum(children_2024) FILTER (WHERE providers_bcba = 0)      AS children_in_zero_bcba_counties
    FROM county_counts WHERE rucc_2023 IS NOT NULL
    GROUP BY 1 ORDER BY 1
"""
print("\n=== MAIN RESULT: BCBAs per 10,000 children, metro vs rural ===")
print(con.execute(RURAL_SQL.format(group_col="metro_rural")).df().to_string(index=False))

print("\n=== Same, splitting rural into next-to-metro vs remote ===")
print(con.execute(RURAL_SQL.format(group_col="rurality")).df().to_string(index=False))

print("\n=== 10 counties with the most children and ZERO BCBAs ===")
print(con.execute("""
    SELECT state_name, county_name, metro_rural, children_2024
    FROM county_counts WHERE providers_bcba = 0
    ORDER BY children_2024 DESC LIMIT 10
""").df().to_string(index=False))

print(f"\nSaved: {CLEAN / 'providers_clean.csv'}")
print(f"Saved: {CLEAN / 'county_provider_counts.csv'}")

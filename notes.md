# Decision log
## Data versions
- NPPES file: November 2026 (V2)
- ZIP → county: Census 2020 ZCTA-to-county relationship file (`data/raw/zcta_county_2020.txt`)
- Rural-urban: USDA ERS 2023 Rural-Urban Continuum Codes (`data/raw/rucc_2023.csv`)
- BCBA totals: BACB region-specific certificant data, BCBA column, fetched 2026-12-02 from https://services.bacb.com/o.php?page=101134 (`data/raw/bacb_state_bcba_2026.csv`). US total 80,163 (incl. 50 in territories) + 3,063 BCBA-D. Worldwide 88,013 as of 2026-10-01 (bacb.com/bacb-certificant-data).
- Population: Census county population by age, cc-est2024-agesex-all, YEAR=6 = July 1, 2024 (`data/raw/county_agesex_2024.csv`)

## Decisions
- 2026-11-30: Didn't unzip the full file (12 GB, not enough disk space). Streamed it and kept rows with 9 autism-relevant taxonomy codes.
- 2026-11-30: Kept individuals only (Entity Type 1), active NPIs only, and only providers whose **primary** taxonomy is one of the 9 codes. Used practice location address (not mailing).
- 2026-11-30: Grouped providers as diagnostic (dev-behavioral peds, child psych, child neuro, child psychologist), ABA (BCBA, assistant, technician), and therapy (SLP, OT).
- 2026-11-30: ZIPs that cross county lines are assigned to the county with the most land area of that ZIP. ZIP ≠ ZCTA exactly, so some PO-box ZIPs don't match.
- 2026-11-30: Excluded Connecticut. The 2020 ZIP file uses old CT counties and the 2024 population file uses new planning regions, so they can't be joined.
- 2026-12-02: Switched rates from total population to children under 18 (POPESTIMATE − AGE18PLUS_TOT), reported per 10,000 children. Autism services are mostly used by children, so this is the population at need.
- 2026-12-02: Main measure is BCBAs (taxonomy 103K00000X) per 10,000 children, matching the project question ("behavior analysts per child"). Technicians are excluded from it: they can't bill independently and would swamp the count (606k vs 111k).
- 2026-12-02: Rural = USDA RUCC 4–9 (nonmetro); Metro = RUCC 1–3. Also split rural into next-to-metro (4, 6, 8) and remote (5, 7, 9).
- 2026-12-02: Report both the pooled rate (all BCBAs / all children in the group) and the median county rate (typical county).
- 2026-12-02: Checked NPPES against the BACB. NPPES overcounts BCBAs: 109,756 in 50 states + DC vs 80,113 BACB-certified (1.37×). Causes: stale records, technicians using the behavior analyst code, 68,863 records with blank credentials.
- 2026-12-02: The BACB count is treated as the true number. NPPES is used only for WHERE within a state BCBAs are: county counts are scaled so each state adds up to its BACB total (`scripts/02_adjust_bcba_to_bacb.py`). Also dropped 2,527 NPPES BCBA records whose credential says RBT/BCaBA and not BCBA.
- Caveat: the adjustment assumes NPPES overcounts evenly across counties within a state. Nevada (6.6×), Oklahoma (4.2×) and New Mexico (4.1×) are far off and worth a closer look.
- 2026-12-02: Moved script to `1_provider_deserts/scripts/` to match the guide's folder layout.
- Caution: very small counties have unstable rates (smallest has 6 children). Consider a minimum child population before ranking counties.

## Counts
- NPPES filtered to 9 taxonomy codes → 1,177,240 rows
- Active individuals, primary specialty in list, US address → 1,082,825
- ZIP didn't match a county → 3,481 dropped
- In Connecticut (excluded) → 7,160 dropped; 1 other (VT) dropped
- Providers counted in county table → 1,072,183 across 3,135 counties
- Counties with zero diagnostic providers → 2,207 (12.0M children)
- National rate per 10,000 children → BCBA 15.10, diagnostic 2.22, ABA (all) 99.69, therapy 46.17
- All 3,135 counties matched a rural-urban code
- BCBAs per 10k children: Metro 16.80 (1,179 counties) vs Rural 4.22 (1,956 counties), so rural is ~4× lower
- Counties with zero BCBAs: Metro 238 (20.2%, 1.1M children) vs Rural 1,170 (59.8%, 3.5M children)
- Rural next-to-metro: 4.15 per 10k, 53.0% zero-BCBA; rural remote: 4.38 per 10k, 67.7% zero-BCBA
- (The rates above are raw NPPES. The adjusted ones below are the ones to report.)
- NPPES BCBA records 110,919 → 108,392 after dropping RBT/BCaBA credentials
- Adjusted to BACB: 78,540 BCBAs in county table (CT excluded)
- **Adjusted BCBAs per 10k children: Metro 12.02 vs Rural 3.33 (~3.6× lower). Median county: Metro 4.48, Rural 0.00. Zero-BCBA counties: Metro 240, Rural 1,186**

# Decision log
## Data versions
- NPPES file: November 2026 (V2)
- ZIP → county: Census 2020 ZCTA-to-county relationship file (`data/raw/zcta_county_2020.txt`)
- Population: Census county population by age, cc-est2024-agesex-all, YEAR=6 = July 1, 2024 (`data/raw/county_agesex_2024.csv`)

## Decisions
- 2026-11-30: Didn't unzip the full file (12 GB, not enough disk space). Streamed it and kept rows with 9 autism-relevant taxonomy codes.
- 2026-11-30: Kept individuals only (Entity Type 1), active NPIs only, and only providers whose **primary** taxonomy is one of the 9 codes. Used practice location address (not mailing).
- 2026-11-30: Grouped providers as diagnostic (dev-behavioral peds, child psych, child neuro, child psychologist), ABA (BCBA, assistant, technician), and therapy (SLP, OT).
- 2026-11-30: ZIPs that cross county lines are assigned to the county with the most land area of that ZIP. ZIP ≠ ZCTA exactly, so some PO-box ZIPs don't match.
- 2026-11-30: Excluded Connecticut. The 2020 ZIP file uses old CT counties and the 2024 population file uses new planning regions, so they can't be joined.
- 2026-12-02: Switched rates from total population to children under 18 (POPESTIMATE − AGE18PLUS_TOT), reported per 10,000 children. Autism services are mostly used by children, so this is the population at need.
- Caution: very small counties have unstable rates (smallest has 6 children). Consider a minimum child population before ranking counties.

## Counts
- NPPES filtered to 9 taxonomy codes → 1,177,240 rows
- Active individuals, primary specialty in list, US address → 1,082,825
- ZIP didn't match a county → 3,481 dropped
- In Connecticut (excluded) → 7,160 dropped; 1 other (VT) dropped
- Providers counted in county table → 1,072,183 across 3,135 counties
- Counties with zero diagnostic providers → 2,207 (12.0M children)
- National rate per 10,000 children → diagnostic 2.22, ABA 99.69, therapy 46.17

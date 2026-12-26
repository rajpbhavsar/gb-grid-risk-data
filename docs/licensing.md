# Licensing and attribution

**Code:** MIT, copyright Raj Bhavsar (see `LICENSE`). **Data:** the MIT licence does *not* relicense third-party data. Each source keeps its own terms, which every release must carry.

Terms were reviewed on 2026-11-18 and re-checked on 2026-11-19 from the pages linked below; every clause quoted here was found verbatim on 2026-11-19. Both publishers may change their terms, so re-check before every public release.

Checked again on 2026-12-26: both NESO datasets still show the NESO Open Data Licence, and its text still permits redistribution with attribution. The Elexon Developer Portal (<https://developer.data.elexon.co.uk/>) states that the Insights Solution APIs are "governed by the BMRS Data Licence Terms and the BMRS API Terms of Use Policy". The Elexon licence pages themselves could not be opened by an automated check that day.

## NESO Data Portal

- Licence: **NESO Open Data Licence v1.0** (<https://www.neso.energy/data-portal/neso-open-licence>), based on OGL v3.0 with NESO amendments. Licences are assigned per dataset. Both datasets used here (network congestion, constraint breakdown) show "NESO Open Data Licence" in their CKAN metadata.
- Permits copying, publishing, distributing, adapting and commercial use, subject to attribution.
- Required attribution: **"Supported by National Energy SO Open Data"**.
- Conditions: no implied endorsement or official status; supplied "as is" with no warranty; NESO may throttle excessive API use. NESO states the terms are compatible with CC BY 4.0.
- Datasets: network congestion forecast and actual (resource `aa9d4303-b7ec-4881-be07-16bad8824ab6`); constraint breakdown costs and volume (package `fb56b46e-cef3-4eb8-9294-0ca19769b7eb`, one resource per financial year).

## Elexon BMRS (Insights Solution)

- Licence: **"Licence to use BMRS open data"** (Elexon page title; no version number) (<https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/>). It grants a worldwide, royalty-free, perpetual, non-exclusive licence to copy, publish, distribute, adapt and use commercially.
- Required attribution (verbatim from the licence page): **"Contains BMRS data © Elexon Limited copyright and database right [year]."** This statement must also be passed on in any sub-licence.
- Conditions: no implied endorsement; do not misrepresent the data or its source; no warranty.
- API terms (<https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-use-bmrs-api/>): Elexon may limit misuse, and repeatedly polling for half-hourly data is cited as misuse. This pipeline makes one request per settlement date or publish day, at least 0.5 s apart, for historical backfill. It does not poll for real-time data. The endpoints used need no API key.
- Datasets: DISEBSP system prices, FUELHH (wind), INDO/ITSDO demand outturn, NDF demand forecast, WINDFOR wind forecast.

## Per-table summary

| Table / archive | Source | Governing licence | Redistribute and adapt | Required attribution | Other conditions |
|---|---|---|---|---|---|
| `system_prices`, `wind_outturn`, `demand_outturn`, `wind_forecast`, `demand_forecast` | Elexon BMRS (Insights Solution API) | Elexon "Licence to use BMRS open data" (for non-BSC parties, clause 1.7 of the API terms) | yes, including commercially | "Contains BMRS data © Elexon Limited copyright and database right [year]", with a link to the licence where possible; must pass to sub-licensees | no implied endorsement; do not misrepresent the data; no warranty |
| `constraint_costs`, `boundary_limits` | NESO Data Portal (CKAN `license_title`: NESO Open Data Licence, checked 2026-11-19) | NESO Open Data Licence v1.0 | yes, including commercially | "Supported by National Energy SO Open Data" | no implied endorsement; protect NESO logos and trademarks; no warranty |
| Raw archive (`...-raw.tar.gz`) | both, as received | as for the corresponding tables | yes | both statements | as above |
| Data archive | both | both licences; not relicensed | yes | both statements (`ATTRIBUTION.md`) | as above |
| Code (Python package, scripts) | this project | MIT | yes | MIT notice (copyright Raj Bhavsar) | none |

**API use.** Elexon's API terms ("Licence to use BMRS APIs") allow Elexon to monitor usage. They name as misuse, for example, calling the API "more than once in a half hour period for data that is only updated on a half hourly basis". The 2025 backfill made one request per date and dataset, at least 0.5 s apart. Those terms also describe registering for an API key through the Elexon Portal; the Insights Solution endpoints used here returned data without a key when retrieved in November 2026. NESO may throttle excessive use of its API.

## Imperial RCS

If a publication uses outputs produced on Imperial's HPC, include in the acknowledgements or references: "We acknowledge computational resources and support provided by the Imperial College Research Computing Service (http://doi.org/10.14469/hpc/2232)."

## Redistribution assessment by platform (2026-11-18)

Both source licences permit copying, publishing, distributing and adapting the data, including commercially. They require the attribution statements above and a link to the licence where possible. The Elexon licence also requires that "the same attribution statements must be contained in any sub-licences of the BMRS Data that You grant, together with a requirement that any further sub-licences do the same". So the data is distributed **under the source licences**. It is not relicensed under CC BY or CC0.

| Platform | What goes there | Licence field | Notes |
|---|---|---|---|
| GitHub (repository) | code, docs, tiny fixtures only | MIT (code) | No data builds in git. |
| GitHub Releases | release notes, the software package (wheel and sdist), and optionally the data archive | MIT for code; data per `ATTRIBUTION.md` | The data archive carries `ATTRIBUTION.md`, `README.md`, `CITATION.cff` and `SHA256SUMS`. |
| Zenodo | the data archive (`gb-grid-risk-data-<coverage>-v<version>.tar.gz`) | "Other (Attribution)" (`other-at`), with both licences and attribution statements in the description and notes | Gives the DOI and long-term archival copy. Draft: `zenodo.json` in the release's `-publication` folder. |
| Kaggle | the contents of the data archive | "other" (licence stated in the description) | Draft: `kaggle_dataset-metadata.json` in the release's `-publication` folder, created with `isPrivate: true`. |

Raw API responses (the separate `...-raw.tar.gz`, produced by `gbgrid release --include-raw`) fall under the same terms as the derived tables. The raw archive is not public, and there is no current plan to publish it. As of 0.2.1, nothing has been deposited on Zenodo or Kaggle; the table above describes the plan for each platform.

## Release rules

1. Every data release includes `ATTRIBUTION.md` (generated by `gbgrid release`) with both statements, the licence names and links.
2. A Zenodo/Kaggle data licence must not be more permissive than the sources allow. Use Zenodo "Other (Attribution)" and Kaggle "other", and state both source licences and attribution statements in the description (see the table above). Do not label the data CC0 or CC BY.
3. Elexon-derived tables may be redistributed under the BMRS licence with the attribution above. This is our reading of the licence page, not legal advice.
4. The repository itself ships only tiny trimmed API excerpts as test fixtures, with these attributions.

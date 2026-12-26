# Changelog

## 0.2.1 – 2026-12-26

Package fix. The data is unchanged: use the 0.2.0 data archive.

### Fixed
- `asof_features` could leave demand-forecast features empty during British Summer Time. Settlement dates are London dates, but the function chose which dates to read from the UTC date of the last target. When the targets ended at 23:00 or 23:30 UTC in summer, those periods belong to the next settlement date, and their vintages were not read.
  - Affected: `demand_forecast_*` features of up to two half-hours at the end of a batch, when targets are read from a data folder. For 2025 this can happen on the 210 UTC days from 30 March to 25 October.
  - Not affected: batches made of whole settlement days, a full calendar year, wind features, `forecast_asof`, and forecasts passed in `frames`.
  - The features were missing, not wrong. No later vintage was used, and `report` showed the reduced coverage.
- `asof_features` could select vintages published after the decision time if the caller's decision column was named `_key`, an internal name. Unlike the bug above, this leaked future information, and `report` still said the leakage check had passed. Column names no longer affect the selection. The default names were never affected.
- Targets, decision times and `frames` in any time zone are now accepted. London-time targets previously raised an error when read against a data folder.
- Empty targets return empty features instead of an error.

### Checked
- Rebuilding from the original source responses reproduces all nine Parquet files of 0.2.0 byte for byte. The notebooks and the case study give the same results with both versions.

### Changed
- README: download links, checksums and installation. It no longer says the release is pending.
- The dataset card written by `gbgrid release` no longer says the raw source responses are published.
- Continuous integration also runs on Windows and macOS.

### Corrections to 0.2.0
- System prices were described as the "latest settlement run" or "latest revision". The source does not identify the run, and creation times suggest that most values come from a calculation about a day after delivery. The values are unchanged; the documentation now says this.
- The `README.md` inside the 0.2.0 data archive says that the raw source responses "are published separately". They are not public. The archive itself is left unchanged so that its checksum stays valid.
- The forecast tables were said to hold "every" published vintage. They hold every vintage that Elexon returned in November 2026 for publication dates from 30 December 2024 to 31 December 2025.

## 0.2.0

First data release: calendar 2025.

### Data
- Six historical tables for 2025:
  - `system_prices` (Elexon DISEBSP);
  - `wind_outturn` (FUELHH);
  - `demand_outturn` (INDO, ITSDO);
  - `wind_forecast`, with WINDFOR vintages and their publish times;
  - `demand_forecast`, with NDF vintages and their publish times;
  - `constraint_costs` (NESO).
- One rolling snapshot: `boundary_limits` (NESO OTF), retrieved 18 November 2026. Its data dates run from 26 December 2025 to 23 May 2027. It is not 2025 history.
- Validation has no failures and two source-related warnings: NESO has no constraint-cost row for 8 April 2025, and 471 exact duplicate NDF records were removed.
- Three files are built for each release, each with its own checksum:
  - a data archive (tables, README, data dictionary, `DATASET_HEALTH.md`, attribution, `CITATION.cff`, `SHA256SUMS`);
  - a raw archive (the source responses), which is preserved but was not published with 0.2.0;
  - the Python package.

  The data and raw archives are byte-reproducible from the same build.

### Point-in-time model
- Every row carries `information_class`, `available_at_utc` and `available_at_basis`.
- Forecast tables keep successive vintages, not only the latest. NESO boundary `actual` values published before their week are `ex_ante_published`, not forecasts.
- `gbgrid.asof.asof_features`:
  - selects, for each target period, the latest forecast vintage whose source publication time is at or before the decision time;
  - requires the decision to precede the period start by default (`mode="retrospective"` is explicit);
  - refuses ex-post tables;
  - returns a coverage report.

  It guarantees consistency with source-reported publication times, not historical version integrity.

### Package
- `gbgrid.data`:
  - `read` (date and year filters);
  - `available`;
  - `fetch` (checksum verified before extraction, re-verified cache with repair, extraction of regular files only);
  - `verify_release`.
- Command line: `gbgrid fetch`, `build`, `verify`, `health` and `release`.
- Resumable, rate-limited fetching with an immutable raw archive, deterministic Parquet, manifests with input lineage, and structured validation.
- Supported Python versions: 3.10 to 3.13.

### Analyses and documentation
- Two notebooks, a case study of 8 January 2025, and research examples on price tails, wind and demand comparisons, and constraint costs.
- Data dictionary, dataset health report, data quality and source anomalies, methodology, provenance, licensing, and Imperial CX3 (PBS Pro) workflow.
- The comparability of WINDFOR and FUELHH was assessed: the forecast–metered gap is strongly associated with NESO constraint volumes, and it is not read as forecast error.

## 0.1.0 – 2026-11-18
- First modular release candidate.
- Elexon price archive and normalisation.
- NESO published boundary limits archive and normalisation.
- Separated grains and explicit ex-post/vintage warnings.
- Offline tests for schema, negative prices, retroactive publication, duplicates, DST days and pagination.
- Manual candidate build workflow only, no automatic release.
- No live data backfill performed in the execution environment.

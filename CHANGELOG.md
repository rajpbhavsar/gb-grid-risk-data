# Changelog

## 0.2.0

First data release: calendar 2025.

### Data
- Six historical tables for 2025:
  - `system_prices` (Elexon DISEBSP);
  - `wind_outturn` (FUELHH);
  - `demand_outturn` (INDO, ITSDO);
  - `wind_forecast`, with every WINDFOR vintage and its publish time;
  - `demand_forecast`, with every NDF vintage;
  - `constraint_costs` (NESO).
- One rolling snapshot: `boundary_limits` (NESO OTF), retrieved 18 November 2026. Its data dates run from 26 December 2025 to 23 May 2027. It is not 2025 history.
- Validation has no failures and two source-related warnings: NESO has no constraint-cost row for 8 April 2025, and 471 exact duplicate NDF records were removed.
- Three release files, each with its own checksum:
  - a data archive (tables, README, data dictionary, `DATASET_HEALTH.md`, attribution, `CITATION.cff`, `SHA256SUMS`);
  - a raw archive (the source responses);
  - the Python package.

  The data and raw archives are byte-reproducible from the same build.

### Point-in-time model
- Every row carries `information_class`, `available_at_utc` and `available_at_basis`.
- Forecasts keep every vintage. NESO boundary `actual` values published before their week are `ex_ante_published`, not forecasts.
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

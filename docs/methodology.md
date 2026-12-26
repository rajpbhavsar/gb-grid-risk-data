# Methodology

## Research questions

The dataset is built to support four connected questions about GB's electricity system:

- **A. Balancing-market risk.** How do imbalance prices behave in extreme conditions: spikes, negative prices, clustering, volatility and tails?
- **B. Renewable integration.** How do forecast wind and demand conditions, and forecast errors where forecast and outturn are comparable, relate to balancing outcomes and extreme settlement prices? This requires separating forecasts that were available before delivery from measurements available only afterwards.
- **C. Transmission constraints.** How do boundary limits and constraint costs evolve? Limits, flows, actions and costs are separate quantities.
- **D. Market design.** How can congestion-related risk be characterised in a national wholesale market where local constraints are resolved through separate system operation?

These questions shape the design choices below. Statistical associations in this dataset are not causal effects; causal claims need an identification strategy beyond the data.

## Design principles

1. **Source-preserving fact tables.** Each table keeps the source's natural grain and meaning. Derived panels are separate, versioned research products that must declare a decision time.
2. **Immutable raw archive.** Every API response is stored byte for byte with its retrieval time and checksum, so any processed value can be traced back to the exact bytes it came from (see `provenance.md`).
3. **Explicit information classes.** Every row says what kind of knowledge it represents and when, if ever, it could verifiably have been known.
4. **Fail closed.** Calendar, timestamp, schema and key violations stop the build. Descriptive anomalies (negative prices, source gaps) are reported, never "repaired".
5. **Lean tooling.** The volumes are small: for 2025 we estimate about 15 MB of compressed raw data and under 10 MB of Parquet (see `data_quality.md` for the measured pilot). So the stack is the Python standard library plus pyarrow (typed, deterministic Parquet), pandas (validation and analysis) and tzdata. No distributed computing or database server is needed.

## Information classes

| Class | Meaning | Tables |
|---|---|---|
| `ex_post_observation` | Measured fact with a source publish timestamp | `wind_outturn`, `demand_outturn` |
| `forecast_published` | Forecast with a source-stated publication time | `wind_forecast`, `demand_forecast`, `boundary_limits` forecasts published before their data date |
| `ex_post_revisable` | Version returned at retrieval, which may since have been revised; earlier versions are not published by the source | `system_prices`, `constraint_costs`, `boundary_limits` actuals published on/after their week |
| `unknown_asof` | Historical availability cannot be established | `boundary_limits` forecasts published on/after their data date |
| `ex_ante_published` | A value the source does not label as a forecast (e.g. NESO's `actual`) published before the period it describes, with a known publication date. Later publications may supersede it. | `boundary_limits` actuals published before their week |

`available_at_utc` / `available_at_basis` encode availability:

- `source_publish_time`: exact UTC publish time given by the source (BMRS `publishTime`).
- `publication_date_next_day_utc`: for date-only publication fields, 00:00 UTC on the following day. This is a conservative bound: it is never earlier than the real release time.
- `unknown`: no defensible availability time (`available_at_utc` is null).

`gbgrid.asof.known_at` and `forecast_asof` accept only the first two bases by default. Using `unknown`-basis rows as features requires an explicit opt-in, which makes the analysis ex post.

### Time fields

| Concept | Column(s) | Note |
|---|---|---|
| Event / delivery time | `start_time_utc`, `settlement_date` + `settlement_period`, `data_date`, `date` | what the value refers to |
| Forecast issue / publication | `published_at_utc` | BMRS publish time of a forecast vintage |
| Source publication | `published_at_utc` (outturns), `publication_date` (NESO, date only) | |
| Source record creation | `source_created_at_utc` (system prices) | creation time of the *returned* version, not first publication |
| Retrieval | `retrieved_at_utc` | when this pipeline fetched the snapshot |
| Revision identity | `source_snapshot` | immutable raw snapshot; re-fetches add new snapshots |

## GB settlement calendar

A settlement day runs from 00:00 to 24:00 Europe/London time, in 30-minute periods. The spring clock change gives a 46-period day and the autumn change a 50-period day. `gbgrid.settlement` derives period start times from the IANA time-zone rules. Validation then checks that every source-supplied `startTime` matches the calendar and that every settlement day is complete (`utc_matches_gb_calendar`, `settlement_day_complete`). Tests cover 2024–2027, including all clock changes.

## Source-specific decisions

- **System prices (Elexon DISEBSP).** The endpoint returns one version per period, with no run identifier. `createdDateTime` appears to refer to the returned version: for 94% of 2025 periods it is about 24 hours after delivery (see issue 5 in [data_quality.md](data_quality.md)). It is therefore not a first-publication time. Prices are classed `ex_post_revisable` and are targets/descriptors, never as-of features. Re-fetching with `--refresh` archives later versions alongside the first.
- **Wind forecast (Elexon WINDFOR).** These are NESO forecasts as published on BMRS: eight vintages a day, hourly targets, explicit UTC `publishTime`. Vintages also contain targets that have already started (negative horizons); these are kept but flagged. We chose WINDFOR over the NESO portal's "Historic Day Ahead Wind Forecast" resource. In that resource `Forecast_Timestamp` is a timezone-less local time that, on the days checked, falls *after* the start of many target periods (for example 08:45 on the target day), so its issue-time meaning cannot be verified (see `data_quality.md`).
- **Demand forecast (Elexon NDF).** Every vintage that Elexon returns for each UTC publication day is stored. Rows identical in every column (seen in real responses) are dropped and counted. Conflicting duplicates fail the build.
- **Outturns (Elexon FUELHH wind, INDO/ITSDO demand).** Keyed by settlement date and period, with BMRS publish time. Validation checks that nothing is published before its period ends.
- **Boundary limits (NESO OTF network congestion).** A rolling six-month window, forward and back, with several publication dates per data date. Only archiving snapshots over time builds a longer history; 2025 limits before 2025-12-26 are not in the live resource.
- **Constraint costs (NESO constraint breakdown).** One resource per financial year (April–March). NESO states that tags "can occasionally be changed post event" and the data refreshed, hence `ex_post_revisable`. Some cost columns are typed as text in the source; they are parsed explicitly. Volumes keep the source sign convention.

## Build process

`gbgrid fetch` → raw snapshots per partition (resumable) → `gbgrid build` → normalise → type (Arrow schema) → drop exact duplicates → sort by full row → validate → one Parquet file per table and event year → `manifest.json` with checksums and input lineage. A build with `--asof <UTC time>` uses only snapshots retrieved by that time, so past builds can be reconstructed exactly. With identical inputs and pyarrow version, output files are byte-identical; this is tested.

## Example research tasks (not yet benchmarks)

1. **Extreme system-price events.** Predict a threshold crossing at a declared decision time, with thresholds estimated on training data only. Baselines: rolling base rate and regularised logistic regression. Metrics: Brier score, calibration, PR-AUC.
2. **Constraint costs and wind.** Describe ex-post relationships between wind outturn, constraint costs and boundary limits at a common, explicitly aggregated grain (daily/weekly), without causal claims.
3. **Balancing actions and constraints.** Describe system-tagged action volumes. Tags do not uniquely identify a boundary or a redispatch motive.

No forecasting-skill claims are made until a chronological backtest with leakage tests exists.

# Data quality

## Checks run on every build (`gbgrid build`)

| Check | Applies to | Failure mode |
|---|---|---|
| `schema` (exact Arrow types incl. UTC timestamps) | all | fail |
| `required_not_null`, `primary_key_unique` | all | fail |
| `exact_duplicate_source_records_removed` | all | warn (count reported) |
| `information_class`, `availability_basis_consistent` | all | fail |
| `settlement_period_valid`, `utc_matches_gb_calendar` | half-hourly tables | fail |
| `settlement_day_complete` (46/48/50 per actual date) | prices, outturns | fail |
| `window_coverage` | all except boundary limits | fail for complete-calendar tables (warn with `--allow-gaps`), otherwise warn |
| `single_imbalance_price` (SSP = SBP) | system prices | warn |
| `published_after_period_end` | outturns | warn |
| `daily_continuity` | constraint costs | warn |
| `late_publication_over_2h`, `suspect_outturn_drops` | outturns / wind outturn | info (listed, never altered) |
| `price_extremes`, `forecast_horizons`, `boundary_publication`, `numeric_summary`, `missing_values`, `dst_day_lengths` | as relevant | info |

Negative and extreme prices are reported, never rejected or capped. Missing data is never interpolated. Every check result for a build is in its `validation_report.json` / `.md`.

## Calendar 2025 build (Imperial CX3, 2026-11-18)

**Lineage:**
- Fetch: CX3 job 3021514, 2026-11-18. 1,833 HTTP requests, 0 failures, 16 min 25 s.
- Raw archive: 1,874 immutable snapshots, 25.6 MB (2025 plus the pilot). Each snapshot records the gbgrid version that fetched it (0.2.0.dev0). The fetch code is unchanged in the public source revision.
- Build: a release build's exact code revision, parameters, input snapshots and output checksums are in that release's `manifest.json`.
- Typical build resources: 2–4 min, under 1 GB peak memory.
- Parquet output: 4.5 MB in 9 files.

| Table | Rows | Status | Findings |
|---|---|---|---|
| system_prices | 17,520 | pass | 365 complete days (363 × 48, 1 × 46 on 30 Mar, 1 × 50 on 26 Oct); every UTC start matches the GB calendar; SSP = SBP in all periods; 1,121 negative, 75 zero, 15 > £500 and 10 > £1,000 periods; min −£95.00, max £2,900.00/MWh |
| wind_outturn | 17,520 | pass | complete; nothing published before period end; 6 periods published > 2 h late; `suspect_outturn_drops` lists the implausible values (see issue 7) |
| demand_outturn | 17,520 | pass | complete; the same 6 periods published late (values look plausible) |
| wind_forecast | 212,990 | pass | 2,934 vintages; horizons −27.5 h to +66.5 h; 47,109 rows target hours already started at publication (flagged, never used as pre-delivery forecasts) |
| demand_forecast | 1,027,373 | warn | 17,586 vintages; **471 exact duplicate source records removed**; horizons −34.0 h to +44.8 h |
| constraint_costs | 364 | warn | **2025-04-08 missing at source** (window and continuity checks warn) |
| boundary_limits | 16,709 | pass | **rolling snapshot, not 2025 history:** data dates 2025-12-26 to 2027-05-23 (22 rows in 2025; 3,564 rows for weeks after retrieval), 19 publications (2026-06-24 to 2026-11-18), 11 boundaries |

**Reproducibility:**
- `gbgrid verify` passed before and after promotion.
- Rebuild comparisons on the same raw snapshots:
  - Every rebuild so far produced byte-identical Parquet files for tables whose logic did not change.
  - The only differences were intended reclassifications of boundary-limit rows.
- The table rows above describe the boundary classes as of the current code. The 209 boundary `actual` rows published before their week are `ex_ante_published`.

## Phase 1 pilot: 22–28 October 2026

- **Run on CX3:** job 3021413, 1 min 25 s, 87 MB. Retained on RDS as `processed/pilot-2026-10-22_2026-10-28`.
- **Fetch:** 42 partitions, 44 requests, 0 failures.
- **Validation:** all seven tables validated; the 50-period day was complete in every half-hourly table. One warning: 155 exact duplicate NDF records removed.
- **Figure:** `docs/figures/pilot_week_2026-10.png` (system price and metered wind over the clock change).
- **Laptop run earlier the same day:** byte-identical results for the Elexon tables. NESO's boundary resource had grown from 242 to 264 rows for the pilot data date, since it is a rolling source.

## WINDFOR vs FUELHH: not treated as comparable (assessed 2026-11-18)

**Question.** Is `wind_forecast` (Elexon WINDFOR, NESO's national wind forecast) comparable with `wind_outturn` (Elexon FUELHH, metered wind)? Only if it is can their difference be called forecast error.

**Source definitions.**
- Elexon describes WINDFOR as covering "wind farms which are visible to the ESO and have operational metering".
- FUELHH is metered generation aggregated by fuel type.
- Neither definition says whether the forecast describes output before or after balancing and constraint actions, and neither lists its generating units. So the fleet and the basis cannot be reconciled from the documentation.

**Evidence (2025):**
- Comparison: the latest WINDFOR vintage before each hour (median lead time 1.5 h) against the mean FUELHH value for that hour, 8,760 hours, `examples/02_price_vs_wind_demand_asof.py::wind_comparability`.
- WINDFOR exceeds FUELHH by **1,182 MW on average** (ratio of means 1.15). The gap does not shrink at shorter lead times: mean 1,169 MW at 0–2 h vs 1,209 MW at 2–4 h.
- Daily mean gap vs NESO thermal-constraint volume (expressed as average MW): **r = 0.85** over 364 days, and 0.62–0.95 within each month. The least-squares slope is 0.76 and the intercept 96 MW.
- Regressing the daily gap on constraint volume *and* the metered wind level: constraint coefficient 0.77 (SE 0.03), wind-level coefficient −0.008 (SE 0.011), intercept 138 MW (SE 80), R² = 0.73.
- On the 10% of days with the least constraint volume, the median gap is 227 MW.
- Pilot week (22–28 Oct 2026): ratio 1.34, r = 0.92.

**Interpretation (an association, not a proof):**
- Pure forecast error would be expected to centre near zero at short lead times. The gap does not, which points to a systematic component in addition to whatever forecast error it contains.
- If it came mainly from a fleet difference such as embedded wind, it would scale with wind output even on unconstrained days. The wind-level coefficient is about zero and the intercept is small.
- The gap is strongly associated with the daily volume of NESO thermal-constraint actions.
- **Plausible explanation:** WINDFOR forecasts wind output before constraint actions (curtailment or redispatch), while FUELHH records metered output after them.
- **Why this is not established:**
  - The constraint volume covers all technologies and nets actions in both directions, so it is a proxy, not a measure of wind curtailment. That is also consistent with a slope below 1.
  - No source document confirms the forecast's basis.
  - No unit-level reconciliation has been done: accepted bids on wind units, or per-unit forecast and metered data.
  - Other contributors cannot be excluded, such as fleet differences that are not proportional to output.

**Consequence for this dataset:**
- The two series are kept separately. Their difference is reported only as a "forecast–metered gap". It is not labelled forecast error, because it may also contain definitional differences, and it is not labelled curtailment, because that is unconfirmed. Forecast error is not ruled out.
- Two things would be needed to confirm the explanation, or to produce a wind forecast-accuracy measure:
  - a reconstructed unconstrained wind outturn: metered output plus accepted bid volumes on wind units;
  - a unit-level check of which units each series covers.
- Neither is part of this release.

## Known source issues (observed, not repaired)

1. **NESO constraint breakdown has no row for 2025-04-08.** It is the one missing day of the 2025-26 resource (364 of 365). The 2026-27 resource was missing 2026-11-08 at retrieval.
2. **NESO constraint breakdown types "Thermal constraints cost" as text** in the 2025-26 resource. Values are parsed explicitly; field metadata gives units of £ and MWh.
3. **NESO boundary limits (OTF network congestion) are a rolling six-month window, forward and backward:**
   - Data dates span 2025-12-26 to 2027-05-23 at retrieval, so limits for most of 2025 cannot be fetched.
   - `data_date` is a weekly label: Saturdays in 2026, Sundays from 2027-01-03, plus two irregular dates (Fri 2025-12-26, Wed 2026-12-02).
   - `measure_type` keeps NESO's label (`actual` / `forecast`) verbatim.
   - The Wednesday publication already includes `actual` values for the coming week (209 rows, 19 weeks). The source does not say whether a pre-week `actual` is a planned operational limit or a provisional value, and it does not label it a forecast.
   - Those rows are therefore `ex_ante_published`: known in advance, not a forecast.
   - Actual values were revised for only 4 of 528 boundary-weeks across publications.
   - Publications are weekly, with 3 weeks missing between 2026-06-24 and 2026-11-18.
4. **NESO "Historic Day Ahead Wind Forecast"** (`7524ec65-…`) is not used. Its `Forecast_Timestamp` has no timezone and on 2026-10-25 reads 08:45 *on the target day*, so its meaning as an issue time cannot be verified.
5. **Elexon system prices carry no settlement-run identifier.** Values are the version Elexon's API returned in November 2026. For 94% of 2025 periods, `source_created_at_utc` is 24 to 26 hours after the period starts, and no value was created after 2 January 2026. Another 1,056 periods, mostly in August, October and November, were created in later batches. This suggests that most values come from a calculation about a day after delivery, not from the later reconciliation runs, but we have not found Elexon documentation that confirms it. Check against a run-identified source before relying on final settlement values.
6. **Elexon NDF responses contain exact duplicate records:** 155 in the pilot week, 471 in 2025. They also contain vintages restating periods that have already elapsed.
7. **FUELHH wind collapses coinciding with late publication:**

   | Settlement date | Periods | Values | Neighbours | Published |
   |---|---|---|---|---|
   | 2025-03-11 | 22–24 | 0, 0, 1,553 MW | about 9 GW | 1.9–2.9 h after period end |
   | 2025-07-10 | 22–24 | 388, 0, 397 MW | about 2.4 GW | 1.9–2.9 h after period end |
   | 2025-11-27 | 22 | 5,307 MW | about 15 GW | 1.8 h after period end |
   | 2026-10-22 | 22–23 | 1,585, 0 MW | above 9 GW | late |

   Demand outturns published at the same late times look plausible. These are source incidents, not market behaviour.
   - Values are kept as published.
   - `suspect_outturn_drops` lists periods below 25% of the median of their two neighbours on each side. In 2025 it flags 3: 2025-03-11 periods 22–23 and 2025-07-10 period 23.
   - The rule is deliberately conservative: adjacent partial drops (1,553, 388, 397 and 5,307 MW) pull the neighbour median down and are not flagged, but are listed in the table above.
   - `late_publication_over_2h` lists late periods.
   - The research examples include them, and their effect on daily aggregates is small. Analyses sensitive to single periods should exclude them explicitly and say so.

## Not yet validated

- How often values are revised between settlement runs. This needs repeated `fetch --refresh` snapshots, which have not been scheduled yet.
- Historical availability times for system prices and constraint costs. They are `ex_post_revisable` with unknown first-publication time, so they must not be used as features at a decision time.
- Wind forecast accuracy against an unconstrained outturn (see above).
- **Historical version integrity of forecast vintages.**
  - Every WINDFOR and NDF vintage was retrieved on 18 November 2026, using the source's own publication times.
  - If Elexon or NESO revised, replaced or deleted a vintage after publishing it, the retrieved value may differ from what was visible at the time. Nothing in a single retrieval can detect this.
  - What is established is publication-time consistency. Showing that values match what was visible historically needs independent earlier copies or repeated snapshots taken over time.

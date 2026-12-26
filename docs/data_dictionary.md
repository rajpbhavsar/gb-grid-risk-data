# Data dictionary (schema 0.2)

GB Grid Risk Data is published as **separate fact tables, each at its native temporal grain**. There is deliberately no pre-joined "master" table: the sources describe different things (settlements, forecasts, physical measurements, financial costs), at different grains, with different availability times.

All timestamps are timezone-aware UTC (`timestamp[us, tz=UTC]`). Settlement dates are GB (Europe/London) calendar days of 46, 48 or 50 thirty-minute settlement periods.

## What each measure represents

| Table | Measure | Kind of quantity | Information class | Grain |
|---|---|---|---|---|
| `system_prices` | System Sell/Buy Price, NIV, accepted volumes | **Settlement** outcome (ex post, may be revised; settlement run not identified) | `ex_post_revisable` | settlement period |
| `wind_outturn` | Metered wind generation (FUELHH) | **Physical observation** | `ex_post_observation` | settlement period |
| `demand_outturn` | Initial national / transmission demand (INDO, ITSDO) | **Physical observation** (initial estimate) | `ex_post_observation` | settlement period |
| `wind_forecast` | NESO wind generation forecast (WINDFOR) | **Forecast** with BMRS publish time | `forecast_published` | publish time x target hour |
| `demand_forecast` | NESO national demand forecast (NDF) | **Forecast** with BMRS publish time | `forecast_published` | publish time x settlement period |
| `boundary_limits` | Transmission boundary limit (MW) | **Boundary limit** as labelled by NESO (`actual` or `forecast`), not a flow | mixed: see below | weekly data date x publication date |
| `constraint_costs` | Constraint costs (GBP) and volumes (MWh) by category | **Financial cost** and action volume (ex post, refreshed) | `ex_post_revisable` | day |

### How the quantities relate (and what they are not)

- **System price vs. other prices.** The system (imbalance) price settles parties' imbalances after delivery. It is *not* the day-ahead wholesale price, *not* a Balancing Mechanism bid/offer price, *not* a CfD strike or reference price, and *not* a price anyone could trade at in advance. GB has used a single imbalance price since November 2015, so SSP normally equals SBP; the pipeline checks this.
- **Imbalance volume vs. balancing actions.** `net_imbalance_volume_mwh` is the system's net imbalance; `accepted_*_volume_mwh` are the totals of accepted Balancing Mechanism actions; `system_tagged_*` volumes are actions flagged as system (e.g. constraint-related) and removed from price setting. A system-tagged action does not identify which boundary or location caused it.
- **Boundary limit vs. flow vs. cost.** `limit_mw` is the capability NESO states for a boundary. It is not the measured flow, not congestion volume, and not a cost. Constraint *costs* (`constraint_costs`) are the money spent on actions to stay within limits, aggregated nationally per day and category. Limits, flows, actions and costs are four different quantities; this release contains limits and costs, but not flows.
- **Forecast vs. outturn.**
  - `wind_forecast.generation_mw` (WINDFOR, hourly) and `wind_outturn.generation_mw` (FUELHH, half-hourly) are **not treated as comparable**.
  - In 2025 the forecast exceeded metered output by 1.18 GW on average, even 1.5 h ahead.
  - The daily gap is strongly associated with NESO thermal-constraint volume (r = 0.85) and not with the metered wind level.
  - Output removed by constraint actions (curtailment or redispatch) is a plausible explanation. It is not established by source definitions or unit-level reconciliation, so the difference must not be read as forecast error. It may contain forecast error alongside definitional differences (see `data_quality.md`).
  - `demand_forecast` (NDF) and `demand_outturn` (INDO) share one source definition: national demand including transmission losses, excluding station load, pumping and interconnectors. Their difference is a forecast error against an initial outturn.
  - Any error metric must declare (a) which vintage was used (selected *as of* a decision time) and (b) how hourly values are aligned to half-hours.
- **Embedded generation.** FUELHH wind excludes distribution-connected (embedded) wind. National demand values are net of embedded generation. Neither table measures total GB wind output.

### Boundary-limit information classes

`measure_type` keeps NESO's own label (`actual` or `forecast`, from the column suffix) verbatim. Information availability is recorded separately:
- NESO's Wednesday publication already contains `actual` values for the week starting the following weekend (209 rows, 19 data dates, up to 2026-11-18).
- The source does not say whether such a pre-week `actual` is a planned operational limit or a provisional value, and it is not labelled a forecast. These rows are therefore `ex_ante_published`, not `forecast_published`.
- `data_date` is a weekly label (Saturdays in 2026, Sundays from 2027-01-03), not a settlement day.

| Row type | Class | Availability used |
|---|---|---|
| `actual` with `publication_date` < `data_date` | `ex_ante_published` | 00:00 UTC on the day after `publication_date` (conservative bound) |
| `actual` with `publication_date` >= `data_date` | `ex_post_revisable` | same conservative bound |
| `forecast` with `publication_date` < `data_date` | `forecast_published` | same conservative bound |
| `forecast` with `publication_date` >= `data_date` | `unknown_asof` | conservative bound, but this cannot be a pre-delivery forecast vintage |

`publication_date` has day precision only. Using the next UTC midnight can never be earlier than the true release time, whether the date is a UTC or a UK calendar date. NESO republishes rolling windows, so rows from one publication can describe weeks months in the past (`historical_publication_after_data_date`).

### Joining tables safely

Do **not** join tables on calendar date. To build a modelling panel:

1. Declare a decision time for each target (for example D-1 12:00 UTC).
2. Select forecast vintages with `gbgrid.asof.forecast_asof` (latest vintage with `available_at_utc <= decision time`).
3. Use only rows that `gbgrid.asof.known_at` accepts as features. Settlement prices and constraint costs have unknown historical availability and are *targets or ex-post descriptors only*.
4. Aggregate weekly boundary limits and daily constraint costs explicitly; never spread them onto half-hours without saying so.

## Column reference

Generated from `src/gbgrid/schemas.py` (`gbgrid schema`); a test keeps this section in sync.

### `system_prices`

GB imbalance (system) prices and balancing volumes; as returned by Elexon at retrieval (settlement run not identified).  
**Source:** `elexon:DISEBSP`; **Grain:** settlement_date x settlement_period; **Primary key:** `settlement_date, settlement_period`

| Column | Type | Unit | Description |
|---|---|---|---|
| `settlement_date` | date32[day] (required) |  | GB settlement date (Europe/London calendar day). |
| `settlement_period` | int16 (required) |  | Settlement period 1..46/48/50 within the settlement date. |
| `start_time_utc` | timestamp[us, tz=UTC] (required) | UTC | Start of the 30-minute settlement period, UTC. |
| `system_sell_price_gbp_mwh` | double | GBP/MWh | System Sell Price: the imbalance price for the period, calculated after delivery. Since November 2015 it normally equals the System Buy Price. May be negative. |
| `system_buy_price_gbp_mwh` | double | GBP/MWh | System Buy Price: normally equal to the System Sell Price. May be negative. |
| `net_imbalance_volume_mwh` | double | MWh | Net Imbalance Volume (positive = system short). |
| `price_derivation_code` | string |  | Elexon price derivation code. |
| `reserve_scarcity_price_gbp_mwh` | double | GBP/MWh | Reserve Scarcity Price. |
| `replacement_price_gbp_mwh` | double | GBP/MWh | Replacement price (used when no actions remain after flagging/tagging). |
| `replacement_price_reference_volume_mwh` | double | MWh | Replacement price reference volume. |
| `bsad_defaulted` | bool |  | Whether Balancing Services Adjustment Data were defaulted. |
| `sell_price_adjustment_gbp_mwh` | double | GBP/MWh | Sell price adjustment. |
| `buy_price_adjustment_gbp_mwh` | double | GBP/MWh | Buy price adjustment. |
| `accepted_offer_volume_mwh` | double | MWh | Total accepted offer volume. |
| `accepted_bid_volume_mwh` | double | MWh | Total accepted bid volume. |
| `adjustment_sell_volume_mwh` | double | MWh | Total adjustment sell volume. |
| `adjustment_buy_volume_mwh` | double | MWh | Total adjustment buy volume. |
| `system_tagged_accepted_offer_volume_mwh` | double | MWh | Total system-tagged accepted offer volume. |
| `system_tagged_accepted_bid_volume_mwh` | double | MWh | Total system-tagged accepted bid volume. |
| `system_tagged_adjustment_sell_volume_mwh` | double | MWh | Total system-tagged adjustment sell volume. |
| `system_tagged_adjustment_buy_volume_mwh` | double | MWh | Total system-tagged adjustment buy volume. |
| `source_created_at_utc` | timestamp[us, tz=UTC] | UTC | Elexon createdDateTime of the returned (latest) version; not the first publication time. |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `boundary_limits`

NESO Operational Transparency Forum weekly MW limits for major transmission boundaries (rolling six-month window forward and backward), every publication kept.  
**Source:** `neso:network-congestion`; **Grain:** data_date x publication_date x boundary x measure_type; **Primary key:** `data_date, publication_date, boundary, measure_type`

| Column | Type | Unit | Description |
|---|---|---|---|
| `data_date` | date32[day] (required) |  | Weekly label of the limit (Saturdays in 2026, Sundays from 2027-01-03, two irregular dates); not a settlement day. |
| `publication_date` | date32[day] (required) |  | NESO publication date (day precision only). |
| `boundary` | string (required) |  | Boundary name, e.g. B6; B4_B5_MIN is the minimum of B4 and B5. |
| `measure_type` | string (required) |  | Source label kept verbatim: actual or forecast (NESO column suffix). An actual can be published before its week starts; publication timing is in information_class. |
| `limit_mw` | double | MW | Boundary capability/limit. Not a measured flow, congestion volume or cost. |
| `historical_publication_after_data_date` | bool (required) |  | True when publication_date is after data_date (retrospective publication). |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `constraint_costs`

NESO daily balancing costs and volumes for constraint management, by category.  
**Source:** `neso:constraint-breakdown`; **Grain:** date; **Primary key:** `date`

| Column | Type | Unit | Description |
|---|---|---|---|
| `date` | date32[day] (required) |  | Calendar day as labelled by NESO. |
| `financial_year` | string (required) |  | NESO financial-year file the row came from, e.g. 2025-2026. |
| `thermal_constraints_cost_gbp` | double | GBP | Cost of actions for thermal (transmission) constraints. |
| `voltage_constraints_cost_gbp` | double | GBP | Cost of actions for voltage constraints. |
| `increasing_system_inertia_cost_gbp` | double | GBP | Cost of actions to increase system inertia. |
| `reducing_largest_loss_cost_gbp` | double | GBP | Cost of actions to reduce the largest infeed/outfeed loss. |
| `thermal_constraints_volume_mwh` | double | MWh | Volume of thermal-constraint actions (source sign convention). |
| `voltage_constraints_volume_mwh` | double | MWh | Volume of voltage-constraint actions. |
| `increasing_system_inertia_volume_mwh` | double | MWh | Volume of inertia actions. |
| `reducing_largest_loss_volume_mwh` | double | MWh | Volume of largest-loss actions. |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `wind_forecast`

NESO national wind generation forecast vintages as published on BMRS, with publish time.  
**Source:** `elexon:WINDFOR`; **Grain:** published_at_utc x start_time_utc (hourly target); **Primary key:** `published_at_utc, start_time_utc`

| Column | Type | Unit | Description |
|---|---|---|---|
| `published_at_utc` | timestamp[us, tz=UTC] (required) | UTC | BMRS publish time of this forecast vintage. |
| `start_time_utc` | timestamp[us, tz=UTC] (required) | UTC | Start of the forecast target hour. |
| `forecast_horizon_hours` | double | h | start_time_utc minus published_at_utc; negative = target already started. |
| `generation_mw` | double | MW | Forecast wind generation as published in WINDFOR. Not treated as comparable with FUELHH metered output; the gap is strongly associated with constraint volumes (data_quality.md). |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `wind_outturn`

Half-hourly transmission-metered wind generation outturn (FUELHH, fuel type WIND).  
**Source:** `elexon:FUELHH`; **Grain:** settlement_date x settlement_period; **Primary key:** `settlement_date, settlement_period`

| Column | Type | Unit | Description |
|---|---|---|---|
| `settlement_date` | date32[day] (required) |  | GB settlement date (Europe/London calendar day). |
| `settlement_period` | int16 (required) |  | Settlement period 1..46/48/50 within the settlement date. |
| `start_time_utc` | timestamp[us, tz=UTC] (required) | UTC | Start of the 30-minute settlement period, UTC. |
| `published_at_utc` | timestamp[us, tz=UTC] | UTC | BMRS publish time of the outturn value. |
| `generation_mw` | double | MW | Average metered wind generation over the period; excludes embedded wind. |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `demand_forecast`

NESO national demand forecast vintages (NDF) as published on BMRS, with publish time.  
**Source:** `elexon:NDF`; **Grain:** published_at_utc x settlement_date x settlement_period; **Primary key:** `published_at_utc, settlement_date, settlement_period`

| Column | Type | Unit | Description |
|---|---|---|---|
| `settlement_date` | date32[day] (required) |  | GB settlement date (Europe/London calendar day). |
| `settlement_period` | int16 (required) |  | Settlement period 1..46/48/50 within the settlement date. |
| `start_time_utc` | timestamp[us, tz=UTC] (required) | UTC | Start of the 30-minute settlement period, UTC. |
| `published_at_utc` | timestamp[us, tz=UTC] (required) | UTC | BMRS publish time of this forecast vintage. |
| `forecast_horizon_hours` | double | h | start_time_utc minus published_at_utc. |
| `demand_mw` | double | MW | Forecast national demand. |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

### `demand_outturn`

Initial national and transmission-system demand outturn per settlement period.  
**Source:** `elexon:INDO/ITSDO`; **Grain:** settlement_date x settlement_period; **Primary key:** `settlement_date, settlement_period`

| Column | Type | Unit | Description |
|---|---|---|---|
| `settlement_date` | date32[day] (required) |  | GB settlement date (Europe/London calendar day). |
| `settlement_period` | int16 (required) |  | Settlement period 1..46/48/50 within the settlement date. |
| `start_time_utc` | timestamp[us, tz=UTC] (required) | UTC | Start of the 30-minute settlement period, UTC. |
| `published_at_utc` | timestamp[us, tz=UTC] | UTC | BMRS publish time of the initial outturn. |
| `initial_demand_outturn_mw` | double | MW | Initial National Demand Outturn (INDO). |
| `initial_transmission_system_demand_outturn_mw` | double | MW | Initial Transmission System Demand Outturn (ITSDO). |
| `information_class` | string (required) |  | One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof. |
| `available_at_utc` | timestamp[us, tz=UTC] | UTC | Earliest time this row may be treated as known; null when it cannot be established. |
| `available_at_basis` | string (required) |  | How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown. |
| `retrieved_at_utc` | timestamp[us, tz=UTC] (required) | UTC | When this pipeline retrieved the raw snapshot. |
| `source_dataset` | string (required) |  | Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>. |
| `source_snapshot` | string (required) |  | Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes). |

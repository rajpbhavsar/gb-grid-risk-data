# Research examples (calendar 2025)

Three descriptive demonstrations computed from the validated calendar-2025 build:
- Every number below is produced by `examples/research_report.py` (CX3 job `40_analysis.pbs`).
- The full statistics are in that run's `summary.json`.
- To regenerate, run `python examples/research_report.py --processed <build> --out <dir>`.

**Scope.**
- This is ex-post characterisation, not prediction. Nothing here is a forecasting model or a skill claim.
- Associations are not causal effects: wind, demand, interconnector flows, outages and time of day all move together.
- Half-hourly observations overlap in time and are strongly autocorrelated (lag-1 autocorrelation of the price is 0.85), so they are not independent samples. No significance tests are reported.

## A. Balancing-price extremes

### A1. Distribution and tail shares by month

![Imbalance price distribution by month](figures/2025/A1_monthly_price_distribution.png)

- **Source:** Elexon DISEBSP system prices (`system_prices`), as returned in November 2026; settlement run not identified.
- **Period:** 2025 settlement dates, 17,520 settlement periods.
- **Units:** £/MWh; % of settlement periods.
- **Method:** quantiles per settlement month; shares of periods below £0 and above £200 (thresholds fixed in advance).
- **Interpretation:**
  - Overall: median £81.25/MWh, mean £80.56/MWh.
  - Monthly medians fall from £105.0 (January) and £99.1 (February) to £66–68 in May, August and September.
  - Negative prices occur in 6.4% of periods overall. The share is highest in June (15.8%), September (13.3%) and May (9.5%), and lowest in December (0.9%).
  - Prices above £200 cluster in January (32 periods) and October (17 periods).
  - Volatility: the 95th percentile of the absolute change between consecutive periods ranges from £45.9 (December) to £69.0 (January and June).
- **Limitation:** settlement prices under the single imbalance price are not prices anyone could trade at in advance. Monthly quantiles hide timing within the month.

### A2. Empirical tails and clustering

![Empirical price tails](figures/2025/A2_price_tails.png)

- **Source / period / units:** as A1. The y-axis is the share of periods, on a log scale.
- **Method:** empirical exceedance frequencies; no distribution is fitted. Clustering is measured as the run length of consecutive periods in the tail.
- **Interpretation:**
  - **Upper tail:** 1st, 5th, 95th and 99th percentiles are −£29.15, −£5.33, £138.0 and £169.47. The extreme tail is a single event: all 10 periods above £1,000 are on 8 January 2025, settlement periods 31–38 at £2,900.00 and 26–27 at £1,950.00, with the system short (positive net imbalance volume).
  - **Lower tail:** the minimum is −£95.00 (30 March 2025, settlement period 29).
  - **Clustering:** periods above the 95th percentile form 291 runs with a mean length of 3.0 periods (longest 23). Negative prices form 303 runs with a mean length of 3.7 periods (longest 30). If exceedances were independent, mean runs would be about 1.05 periods. Extremes therefore arrive in episodes, not as isolated half-hours.
- **Limitation:** one year is a short sample for tail behaviour, and the 2025 upper tail is dominated by one day. The independence benchmark is a reference value, not a test.

Seasonal shape (median price by local hour, in `summary.json`): the 18:00 local median is the highest of the four hours shown in every season (£100–115). Winter mornings are higher than summer ones (08:00: £95.9 in Dec–Feb vs £75.0 in Jun–Aug).

## B. Renewable integration

### B1. Price by decile of the day-ahead wind forecast

![Price by wind forecast decile](figures/2025/B1_price_by_wind_forecast_decile.png)

- **Source:** Elexon WINDFOR vintages (`wind_forecast`) and DISEBSP (`system_prices`).
- **Period:** 2025; 17,520 settlement periods.
- **Units:** £/MWh; % of periods; GW.
- **Method:**
  - Decision rule: for each settlement period, take the latest WINDFOR vintage published at or before 09:00 UTC on the previous day (`gbgrid.asof.forecast_asof`). This uses information that existed before delivery.
  - Periods are grouped into deciles of that forecast.
- **Interpretation:**
  - The median price is flat at about £82–92 up to the 8th decile (forecast up to 13.9 GW). It then falls to £67.8 (13.9–16.5 GW) and £55.1 (16.5–21.5 GW).
  - The negative-price share rises from 0.1% in the lowest decile to 16.6% and 17.2% in the top two.
  - The 10th percentile of price is £62.5 in the lowest decile and below zero in the top two.
  - The rank correlation between price and the as-of wind forecast is −0.22 (−0.26 with metered outturn).
  - Crossing forecast wind with forecast demand terciles, high wind with low demand has a median price of £19.78 and 32.6% negative periods. Low wind with high demand has a median of £109.0 and none negative.
- **Limitation:** association, not causation. Time of day, season, demand and interconnector flows co-vary with wind.

### B2. Is the wind forecast comparable with metered wind?

![Wind forecast–metered gap vs constraint volume](figures/2025/B2_wind_gap_vs_constraint_volume.png)

- **Source:** Elexon WINDFOR and FUELHH; NESO constraint breakdown (thermal volume).
- **Period:** 2025; 8,760 hours, 364 days (2025-04-08 has no constraint data).
- **Units:** GW (daily means).
- **Method:**
  - Hourly: the latest WINDFOR vintage published before the hour (median lead 1.5 h) against the mean of the hour's two FUELHH half-hours.
  - Daily: the mean gap against the NESO thermal-constraint volume divided by the hours in the day.
- **Interpretation:**
  - The forecast exceeds metered output by 1,182 MW on average.
  - The daily gap is strongly associated with constraint volume (r = 0.85; least-squares slope 0.76, intercept 0.10 GW).
  - With metered wind level added to the regression, its coefficient is −0.008 (SE 0.011) while constraint volume keeps 0.77 (SE 0.03).
  - A plausible explanation is that WINDFOR forecasts output *before* constraint actions (curtailment or redispatch) while FUELHH records metered output *after* them. That is not established: there is no source confirmation and no unit-level reconciliation.
  - The two are **not treated as comparable** as forecast and outturn. Their difference is not reported as forecast error: it may contain forecast error, but cannot be separated from definitional differences with these data (details in `data_quality.md`).
- **Limitation:** thermal-constraint volume covers all technologies and is net of actions in both directions; it is a proxy for wind curtailment, not a measurement of it.

### B3. Day-ahead demand forecast accuracy (comparable pair)

![Demand forecast error by month](figures/2025/B3_demand_forecast_error.png)

- **Source:** Elexon NDF vintages (`demand_forecast`) and INDO (`demand_outturn`). Both are national demand including transmission losses and excluding station load, pumping and interconnectors.
- **Period:** 2025; 17,520 settlement periods; median lead time 26.9 h.
- **Units:** MW.
- **Method:** the NDF vintage known at 09:00 UTC the day before, minus the initial national demand outturn.
- **Interpretation:**
  - Mean error +39.9 MW, mean absolute error 705.7 MW, MAPE 2.8%. The 5th and 95th percentiles of the error are −1,468 and +1,599 MW.
  - Monthly MAE ranges from 585 MW (August) to 934 MW (March). Monthly bias ranges from −278 MW (October) to +308 MW (April).
  - The rank correlation between demand forecast error and net imbalance volume is −0.07, a weak association.
- **Limitation:** the outturn is the *initial* estimate from operational metering. Embedded solar and wind are netted out of national demand, so part of the error reflects embedded-generation forecasting.

## C. Transmission constraints

### C1. Constraint costs by month

![Constraint costs by month](figures/2025/C1_monthly_constraint_costs.png)

- **Source:** NESO constraint breakdown (`constraint_costs`), latest revision at retrieval.
- **Period:** 2025-01-01 to 2025-12-31, 364 days (2025-04-08 missing at source).
- **Units:** £ million.
- **Method:** daily costs summed per calendar month and category.
- **Interpretation:**
  - Total £2,070m: thermal £1,831m (88.5%), voltage £196m, inertia £43m, largest-loss £0.
  - Monthly thermal cost ranges from £47.7m (April) to £220.4m (October), with £190–220m in February, June, September and October.
  - Daily thermal cost: median £3.0m, 95th percentile £16.0m, maximum £23.7m.
- **Limitation:** national daily totals with no location detail. Historical availability is unknown, so the series can serve as a target or descriptor but not as a feature at a decision time.

### C2. Daily thermal constraint cost vs wind energy

![Thermal constraint cost vs wind energy](figures/2025/C2_wind_vs_thermal_cost.png)

- **Source:** NESO constraint breakdown; Elexon FUELHH wind.
- **Period / units:** 2025, 364 days; GWh and £ million.
- **Method:** daily wind energy is the sum of half-hourly FUELHH MW × 0.5 h on the same settlement date. Constraint data is daily, so both series are daily and nothing is spread onto half-hours.
- **Interpretation:** windier days have higher thermal constraint costs (Spearman ρ = 0.62) and larger downward thermal volumes (ρ = −0.60). This is consistent with B2.
- **Limitation:** confounded by outages, demand and interconnector flows. It is descriptive, and FUELHH is metered output, so it already reflects any constraint actions.

### C3. Boundary limits: NESO `actual` vs `forecast` (source labels)

![Boundary limits](figures/2025/C3_boundary_limits.png)

- **Source:** NESO OTF network congestion data (`boundary_limits`), every weekly publication archived.
- **Period:** data dates 2026-06-27 to 2026-11-21 for the actual/forecast pairs. The source is a rolling window, so no 2025 history exists.
- **Units:** GW.
- **Method:**
  - For each boundary and weekly data date: the latest published NESO `actual` (source label) against the latest `forecast` published strictly before the data date.
  - Both are typically published together on the Wednesday before the week (median lead 3 days).
- **Interpretation:**
  - Across 242 pairs on 11 boundaries, NESO's `actual` limits differ from its `forecast` limits in both directions.
  - B9 is lower than forecast in 68% of weeks (median −588 MW), and B4/B5 (minimum) in 77% (median −190 MW).
  - LE1 is higher than forecast in 91% of weeks (median +1,050 MW).
- **Limitation:**
  - These are transfer capabilities, not flows, constraint volumes, costs or curtailment.
  - Publication dates have day precision. Because the two series are published together, this is not a forecast-accuracy measure.

## Reproduce

```bash
qsub -v LABEL=<promoted build label> hpc/jobs/40_analysis.pbs     # on CX3
# or locally against any build directory:
python examples/research_report.py --processed <build> --out <outdir>
```

Contains BMRS data © Elexon Limited copyright and database right 2026. Supported by National Energy SO Open Data.

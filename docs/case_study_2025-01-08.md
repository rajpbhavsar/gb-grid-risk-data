# Case study: 8 January 2025

On 8 January 2025 the GB system price reached £2,900/MWh. This page sets out:
- what the released data shows about that day;
- which forecasts existed at three decision times before the extreme periods.

It describes; it does not explain. Times are UTC; in January, UTC and UK time are the same.

![System price, demand and wind on 8 January 2025, with forecasts as known at three decision times](figures/2025/case_study_2025-01-08.png)

*Top: system price per settlement period. Middle: initial national demand outturn (black) and the national demand forecast (NDF) as published by 09:00 on 7 January, and by 06:00 and 12:00 on 8 January. Each forecast line covers only the periods that start after its decision time. Bottom: metered wind (FUELHH, black) and the WINDFOR wind forecast as published by the same three times. WINDFOR and FUELHH have not been reconciled as like-for-like, so the bottom panel shows each series as published and does not compare them.*

## What was observed

These are all ex-post values. None was known at any decision time.

- **Ten periods above £1,000/MWh.**
  - Settlement periods 26 and 27 (12:30 to 13:30) settled at £1,950/MWh.
  - Periods 31 to 38 (15:00 to 19:00) settled at £2,900/MWh.
  - These ten are every period above £1,000/MWh in the whole of 2025.
- **The day overall:** the median price was £152.93/MWh and the minimum £6.42/MWh below zero.
- **The surrounding fortnight:** no other day from 1 to 15 January had a maximum above £216/MWh.
- **System length:** the net imbalance volume was positive (system short) in all ten periods, between 29 and 552 MWh.
- **Demand and wind:**
  - Initial national demand peaked at 45,841 MW.
  - Metered wind fell from the day's maximum of 13,389 MW to a minimum of 2,250 MW.
  - In the 15:00 period, at £2,900/MWh, demand was 42,169 MW and metered wind was 2,542 MW.
- **Constraint costs:** NESO's thermal constraint cost for the day was £6.80m, the 111th highest of the 364 days in the 2025 table. On this measure, constraint costs were not unusual that day.

## What was known beforehand

Forecasts were selected with `gbgrid.asof.asof_features` in its default predictive mode:
- For each decision time, it uses only the periods that start after that time.
- For each of those periods, it takes the latest vintage whose source publication time is at or before the decision.

Every period after each decision time had a demand and a wind forecast: 48 periods at 09:00 on 7 January, 35 at 06:00 and 23 at 12:00 on 8 January. These are forecasts as retrieved in November 2026. A later revision by the source would not be visible in them.

| Decision time | Periods after it | Median lead time (demand / wind) | NDF for 15:00 | WINDFOR for 15:00 |
|---|---|---|---|---|
| 7 Jan 09:00 (day ahead) | 48 | 27.0 h / 28.0 h | 42,030 MW | 4,295 MW |
| 8 Jan 06:00 | 35 | 9.2 h / 10.5 h | 42,414 MW | 3,288 MW |
| 8 Jan 12:00 | 23 | 6.2 h / 6.5 h | 43,076 MW | 2,803 MW |
| Outturn, known afterwards | | | 42,169 MW (INDO) | 2,542 MW (FUELHH, not comparable) |

For the 15:00 period:

- **Demand:** the forecast was within 1 GW of the initial outturn at all three decision times. The errors were 139 MW below, 245 MW above and 907 MW above the outturn.
- **Wind:** WINDFOR was revised down by 1,492 MW (35%) between the day-ahead vintage and the midday vintage. That is a statement about successive WINDFOR vintages only. It says nothing about forecast accuracy, because WINDFOR and FUELHH have not been shown to measure the same quantity ([data_quality.md](data_quality.md)).

## What this does not show

The release contains prices, imbalance volumes, demand, wind, and daily constraint costs. It does not contain:
- generator availability or outages;
- interconnector flows;
- NESO system notices;
- Balancing Mechanism bids and offers.

So these data cannot say why prices reached £2,900/MWh. Any causal account needs those sources.

System prices are settlement prices, calculated after delivery. They are not prices anyone could have traded at during the day.

## Reproduce

With a data release in `DATA`:

```bash
python examples/case_study_2025_01_08.py --data DATA --out case_study
```

This writes the figure and `case_study.json`, which holds every number above. The analysis job on CX3 (`hpc/jobs/40_analysis.pbs`) runs the same script on each release build.

Contains BMRS data © Elexon Limited copyright and database right 2025. Supported by National Energy SO Open Data.

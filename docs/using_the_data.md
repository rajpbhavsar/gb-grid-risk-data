# Using the data

A data release is a folder of Parquet files, one folder per table and one file per year:

```
gb-grid-risk-data-2025-v0.2.0/
  system_prices/system_prices_2025.parquet
  demand_forecast/demand_forecast_2025.parquet
  ...
  README.md  DATASET_HEALTH.md  ATTRIBUTION.md  CITATION.cff  manifest.json  SHA256SUMS
  docs/data_dictionary.md  docs/data_quality.md  docs/licensing.md
```

Compare the archive's SHA-256 with the one in the README (`sha256sum <file>`, or `Get-FileHash <file>` in PowerShell). After unpacking, `sha256sum -c SHA256SUMS` inside the folder checks each file.

## Plain pandas

```python
import pandas as pd
prices = pd.read_parquet("gb-grid-risk-data-2025-v0.2.0/system_prices")
```

All timestamps are timezone-aware UTC. `settlement_date` is the GB calendar day (46, 48 or 50 half-hour periods).

## With the package

```python
from gbgrid.data import available, fetch, read

folder = fetch(url, sha256)                 # downloads, verifies SHA-256, extracts, caches
available(folder)                           # {'system_prices': [2025], ...}
jan = read("system_prices", folder, start="2025-01-01", end="2025-01-31",
           columns=["start_time_utc", "system_sell_price_gbp_mwh"])
```

How `fetch` works:
- It accepts `https://`, `file://` or a local path.
- Nothing is extracted unless the checksum matches.
- The extracted folder is cached under `$GBGRID_CACHE` (default `~/.cache/gbgrid`).

How `start` and `end` work:
- They are inclusive dates on each table's event-date column (see the data dictionary).
- For hourly wind forecasts, they apply to the UTC date of the target hour.

## What was known when

Each row carries three provenance columns:

| Column | Meaning |
|---|---|
| `information_class` | `forecast_published`, `ex_post_observation`, `ex_post_revisable`, `ex_ante_published` or `unknown_asof` |
| `available_at_utc` | earliest time the row may be treated as known (null if it cannot be established) |
| `available_at_basis` | where that time comes from: the source's publish timestamp, a conservative bound from a publication date, or unknown |

Forecast tables keep the successive vintages that Elexon returned, each with `published_at_utc`. Settlement prices and constraint costs are the versions the sources returned at retrieval, and when they first became available is unknown. Use them as outcomes or targets, not as information available at a decision time. System prices settle imbalances after delivery; nobody could trade at them in advance.

## Forecast features at a decision time

```python
import pandas as pd
from gbgrid.asof import asof_features

targets = read("system_prices", folder, columns=["settlement_date", "start_time_utc"])
day = pd.to_datetime(targets["settlement_date"]).dt.tz_localize("UTC")
targets["decision_time_utc"] = day - pd.Timedelta(hours=15)    # 09:00 UTC on the previous day

features, report = asof_features(targets, data_dir=folder)
```

For 09:00 London time instead of UTC, which matters in summer:

```python
local = pd.to_datetime(targets["settlement_date"]) - pd.Timedelta(days=1) + pd.Timedelta(hours=9)
targets["decision_time_utc"] = local.dt.tz_localize("Europe/London").dt.tz_convert("UTC")
```

For each target period, `asof_features`:

- requires `decision_time_utc < start_time_utc` by default (`mode="predictive"`), and raises `ValueError` otherwise. Use `mode="retrospective"` only to study what had been published by a time at or after the period start; that is not prediction;
- rejects timezone-naive or missing decision and target times;
- collapses exact duplicate vintages and raises on conflicting ones;
- takes the latest vintage with `available_at_utc <= decision_time_utc`, and leaves the value missing when none exists;
- skips vintages issued at or after the start of the target period, because they are not forecasts of it;
- uses only rows with `information_class == "forecast_published"` and an availability time from the source;
- accepts targets in any time zone and any batching: settlement dates are London dates, so in summer the periods starting at 23:00 and 23:30 UTC belong to the next one, and their vintages are read too (fixed in 0.2.1);
- maps half-hour targets to WINDFOR's hourly targets, and to NDF's settlement periods;
- refuses ex-post tables (prices, outturns, costs, boundary limits) with `LeakageError`.

For each source, the output adds the value, issue time, availability time, retrieval time, availability basis and lead time.

`report` gives, per source:
- rows read;
- rows excluded for unverifiable availability;
- rows excluded because they were issued after the target started;
- coverage;
- lead-time quantiles.

It also reports the mode, how many targets have a decision time at or after their start, and the guarantee that applies.

Lower-level helpers: `known_at(df, t)` keeps the rows available at time `t`. `assert_known_at(df, t)` raises if any row was not.

### What this does and does not guarantee

There are two different properties.

1. **Publication-time consistency (guaranteed).** Every selected vintage has a source-reported publication time at or before its decision time, and the join never picks a later one.
2. **Historical version integrity (not established).** This would mean the values match exactly what was visible at that moment. The data was retrieved on 18 November 2026. If Elexon or NESO revised, replaced or deleted a vintage after publishing it, the retrieved value may differ from what was visible then, and nothing in these data can detect that.

Further limits:

- The source publish times are taken as published. A vintage that Elexon or NESO later deleted or replaced cannot be recovered from a retrieval made in 2026.
- System prices and constraint costs are single versions, as returned in November 2026. Most prices were created about a day after delivery and may differ from final settlement values. Other versions, and first-publication times, are not in this release (see issue 5 in [data_quality.md](data_quality.md)).
- The wind forecast and metered wind have not been reconciled as like-for-like, so `wind_forecast` minus `wind_outturn` cannot be read as forecast error. It may contain forecast error alongside definitional differences. See [data_quality.md](data_quality.md).

## Command line

```bash
gbgrid datasets                       # tables, grains, information classes
gbgrid schema                         # the column dictionary
gbgrid verify <folder>/manifest.json  # checksums and row counts
gbgrid health <folder>                # the dataset health summary
```

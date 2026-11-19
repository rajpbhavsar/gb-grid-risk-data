# GB Grid Risk Data

Versioned tables of Great Britain's electricity balancing data for 2025:
- half-hourly imbalance prices;
- wind and demand outturns;
- every published wind and demand forecast vintage;
- NESO constraint costs.

Every row also says what is known about when it became available. Forecasts carry their source publication times, so you can use them only as they were published before a chosen decision time. Values without a source publication time, such as settlement prices, are marked as unknown.

> **Status:** version 0.2.0. Download links and the DOI are added here when the release is published.

![Imbalance price by decile of the day-ahead wind forecast, 2025](docs/figures/2025/B1_price_by_wind_forecast_decile.png)

*GB system price against the wind forecast that was available at 09:00 UTC on the previous day, for all 17,520 settlement periods of 2025.*
- *Forecasts are grouped into ten equal-count bins (deciles) of the forecast value.*
- *The median price stays near £82 to £92/MWh up to a forecast of about 14 GW. It falls to £55/MWh in the windiest decile.*
- *Across the deciles, the share of negative-price periods rises from 0.1% to 17.2%.*
- *This shows an association, not a causal effect. Sources: Elexon WINDFOR vintages and DISEBSP system prices.*

## What is in the data

| Table | What it holds | Grain | Rows (2025) |
|---|---|---|---|
| `system_prices` | System sell and buy price, net imbalance volume, accepted volumes | settlement period | 17,520 |
| `wind_outturn` | Transmission-metered wind generation (FUELHH) | settlement period | 17,520 |
| `demand_outturn` | Initial national and transmission demand (INDO, ITSDO) | settlement period | 17,520 |
| `wind_forecast` | Every published WINDFOR vintage, with its publish time | publish time x target hour | 212,990 |
| `demand_forecast` | Every published national demand forecast (NDF) vintage | publish time x settlement period | 1,027,373 |
| `constraint_costs` | NESO constraint costs and volumes by category | day | 364 |
| `boundary_limits` | NESO weekly boundary limits, as published | week x publication | 16,709 |

The first six tables cover 1 January to 31 December 2025. NESO has no constraint-cost row for 8 April.

`boundary_limits` is different. NESO publishes only a rolling six-month window, so this table is a single snapshot retrieved on 18 November 2026: data dates run from 26 December 2025 to 23 May 2027. It is not 2025 history.

Full coverage, gaps and validation results: [docs/dataset_health.md](docs/dataset_health.md). Column definitions: [docs/data_dictionary.md](docs/data_dictionary.md).

## Why forecast vintages matter

NESO revises its demand and wind forecasts many times a day. Joining each settlement period to the *latest* forecast is the usual shortcut, but it leaks information. For a decision taken at 09:00 UTC the day before, that join uses a forecast published after the decision for every settlement period of 2025, for both demand and wind. For wind, the latest vintage was typically published 15.5 hours after its target hour had begun. A model trained on that join sees the future.

This dataset keeps every vintage with its publish time. `asof_features` picks, for each period, the latest vintage whose source publication time is at or before your decision time, and nothing later.

## Getting the data

Each release publishes three separately versioned files, each with a SHA-256 checksum:

- **Data archive**, e.g. `gb-grid-risk-data-2025-v0.2.0.tar.gz`: Parquet tables, a short README, the data dictionary, a health report, attribution, `CITATION.cff` and `SHA256SUMS`.
- **Raw archive** (`...-raw.tar.gz`): the exact API responses the tables were built from.
- **Python package** `gb-grid-risk-data`: reading, point-in-time joins and the full pipeline.

The first public release is pending approval. Download links and the DOI will be added here when it is published.

The tables are plain Parquet, so pandas alone is enough:

```python
import pandas as pd
prices = pd.read_parquet("gb-grid-risk-data-2025-v0.2.0/system_prices")
```

With the package, you can filter by date and fetch a release with checksum verification:

```python
from gbgrid.data import fetch, read

folder = fetch(url, sha256)        # URL and SHA-256 from the release page; verified before extraction
january = read("system_prices", folder, start="2025-01-01", end="2025-01-31")
```

## Forecasts as they were known

```python
import pandas as pd
from gbgrid.asof import asof_features
from gbgrid.data import read

targets = read("system_prices", folder, start="2025-01-08", end="2025-01-08",
               columns=["settlement_date", "start_time_utc"])
day = pd.to_datetime(targets["settlement_date"]).dt.tz_localize("UTC")
targets["decision_time_utc"] = day - pd.Timedelta(hours=15)          # 09:00 UTC on the previous day

features, report = asof_features(targets, data_dir=folder)           # wind and demand forecast vintages
```

For every feature you get:
- its value;
- when it was issued, when it became available and when it was retrieved;
- the basis of the availability time;
- the lead time.

`report` gives coverage and exclusions. How the selection works:
- Tables that hold outcomes, such as prices, outturns and costs, are refused as features.
- Each decision time must fall before its period starts. `mode="retrospective"` relaxes that check, for studying what had been published by a later time.
- The guarantee is that every selected forecast was published, according to the source, before the decision time.
- The values are as retrieved in November 2026. A source may have revised a vintage after publishing it, and that cannot be detected from these data.

## Examples

- [notebooks/01_balancing_prices_2025.ipynb](notebooks/01_balancing_prices_2025.ipynb): price distribution, monthly pattern and runs of negative prices.
- [notebooks/02_forecast_vintages_asof.ipynb](notebooks/02_forecast_vintages_asof.ipynb): selecting vintages at a decision time, and what a naive join gets wrong.
- [docs/case_study_2025-01-08.md](docs/case_study_2025-01-08.md): the £2,900/MWh prices of 8 January 2025, and what had been forecast beforehand.
- [docs/research_examples.md](docs/research_examples.md): price tails, the wind and demand comparisons, and constraint costs, with methods and limitations.

Install with `pip install -e ".[examples]"` from a clone of this repository. The notebooks need only a data folder.

## Things to know before using it

- System prices are settlement prices calculated after delivery. They are outcomes, not prices anyone could trade at, and their first-publication times are unknown.
- WINDFOR (wind forecast) and FUELHH (metered wind) are not treated as comparable. Their gap is strongly associated with NESO constraint volumes, and the two series' generating units and measurement bases have not been reconciled. The gap may include forecast error, but it cannot be read as forecast error.
- Source anomalies are kept as published and listed, never interpolated.

Details: [docs/data_quality.md](docs/data_quality.md).

## Rebuilding it

The pipeline fetches from the Elexon and NESO APIs, stores each response byte for byte with a checksum, and builds deterministic Parquet with a manifest and a validation report:

```bash
pip install -e ".[dev,examples]" && python -m pytest -q
export GBGRID_DATA_ROOT=/path/to/storage
gbgrid fetch all --start 2025-01-01 --end 2025-12-31
gbgrid build --start 2025-01-01 --end 2025-12-31 --full-range boundary_limits
```

The 2025 release was built on Imperial College London's CX3 cluster ([docs/hpc_setup.md](docs/hpc_setup.md)). How sources are archived and versioned: [docs/provenance.md](docs/provenance.md).

## Documentation

[Documentation index](docs/README.md) · [Data dictionary](docs/data_dictionary.md) · [Dataset health](docs/dataset_health.md) · [Using the data](docs/using_the_data.md) · [Methodology](docs/methodology.md) · [Data quality](docs/data_quality.md) · [Licensing](docs/licensing.md) · [Changelog](CHANGELOG.md)

## Citation, licence and author

Please cite the version you used ([CITATION.cff](CITATION.cff)).

Code is MIT-licensed. The data keeps its source licences, and any use must carry both attributions:

- Contains BMRS data © Elexon Limited copyright and database right 2026.
- Supported by National Energy SO Open Data.

Author and maintainer: Raj Bhavsar, Imperial College London, Department of Chemical Engineering. AI coding assistants were used as development tools under the author's direction; they are not authors. Contributions are welcome ([CONTRIBUTING.md](CONTRIBUTING.md)).

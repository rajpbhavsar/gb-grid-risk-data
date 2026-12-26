"""Typed output schemas: the single source of truth for column names, Arrow types,
units, primary keys and temporal meaning. ``docs/data_dictionary.md`` is tested
against these definitions.
"""
from __future__ import annotations

from dataclasses import dataclass

import pyarrow as pa

TS = pa.timestamp("us", tz="UTC")

#: Information classes (see docs/methodology.md, "Information classes").
EX_POST_OBSERVATION = "ex_post_observation"     # measured fact, source publish time known
FORECAST_PUBLISHED = "forecast_published"       # forecast with source-stated publication time
EX_POST_REVISABLE = "ex_post_revisable"         # version returned at retrieval; earlier versions not published
UNKNOWN_ASOF = "unknown_asof"                   # historical availability cannot be established
EX_ANTE_PUBLISHED = "ex_ante_published"         # non-forecast value (e.g. source label "actual") published
                                                # before the period it describes; may be superseded later
INFORMATION_CLASSES = (EX_POST_OBSERVATION, FORECAST_PUBLISHED, EX_POST_REVISABLE, UNKNOWN_ASOF,
                       EX_ANTE_PUBLISHED)

#: Bases for ``available_at_utc``.
BASIS_PUBLISH_TIME = "source_publish_time"                 # exact source timestamp (UTC)
BASIS_PUBLICATION_DATE = "publication_date_next_day_utc"   # conservative bound from a date-only field
BASIS_UNKNOWN = "unknown"
AVAILABILITY_BASES = (BASIS_PUBLISH_TIME, BASIS_PUBLICATION_DATE, BASIS_UNKNOWN)


@dataclass(frozen=True)
class Column:
    name: str
    type: pa.DataType
    nullable: bool = True
    unit: str = ""
    description: str = ""


@dataclass(frozen=True)
class TableSpec:
    name: str
    source: str
    grain: str
    primary_key: tuple[str, ...]
    event_date_column: str          # used for window filtering and yearly files
    half_hourly: bool               # settlement_date/settlement_period checks apply
    complete_calendar: bool         # every settlement period of every date must exist
    columns: tuple[Column, ...]
    description: str

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def arrow_schema(self) -> pa.Schema:
        return pa.schema([pa.field(c.name, c.type, nullable=c.nullable) for c in self.columns],
                         metadata={b"gbgrid.table": self.name.encode(),
                                   b"gbgrid.primary_key": ",".join(self.primary_key).encode()})


PROVENANCE = (
    Column("information_class", pa.string(), False, "",
           "One of ex_post_observation, forecast_published, ex_post_revisable, ex_ante_published, unknown_asof."),
    Column("available_at_utc", TS, True, "UTC",
           "Earliest time this row may be treated as known; null when it cannot be established."),
    Column("available_at_basis", pa.string(), False, "",
           "How available_at_utc was derived: source_publish_time, publication_date_next_day_utc or unknown."),
    Column("retrieved_at_utc", TS, False, "UTC", "When this pipeline retrieved the raw snapshot."),
    Column("source_dataset", pa.string(), False, "",
           "Source identifier, e.g. elexon:DISEBSP or neso:<CKAN resource id>."),
    Column("source_snapshot", pa.string(), False, "",
           "Raw snapshot directory relative to GBGRID_RAW_DIR (full lineage to exact bytes)."),
)

_SP = (
    Column("settlement_date", pa.date32(), False, "", "GB settlement date (Europe/London calendar day)."),
    Column("settlement_period", pa.int16(), False, "", "Settlement period 1..46/48/50 within the settlement date."),
    Column("start_time_utc", TS, False, "UTC", "Start of the 30-minute settlement period, UTC."),
)


def _f(name: str, unit: str, description: str) -> Column:
    return Column(name, pa.float64(), True, unit, description)


SYSTEM_PRICES = TableSpec(
    name="system_prices", source="elexon:DISEBSP",
    grain="settlement_date x settlement_period",
    primary_key=("settlement_date", "settlement_period"),
    event_date_column="settlement_date", half_hourly=True, complete_calendar=True,
    description="GB imbalance (system) prices and balancing volumes; as returned by Elexon at retrieval (settlement run not identified).",
    columns=_SP + (
        _f("system_sell_price_gbp_mwh", "GBP/MWh", "System Sell Price: the imbalance price for the period, calculated after delivery. Since November 2015 it normally equals the System Buy Price. May be negative."),
        _f("system_buy_price_gbp_mwh", "GBP/MWh", "System Buy Price: normally equal to the System Sell Price. May be negative."),
        _f("net_imbalance_volume_mwh", "MWh", "Net Imbalance Volume (positive = system short)."),
        Column("price_derivation_code", pa.string(), True, "", "Elexon price derivation code."),
        _f("reserve_scarcity_price_gbp_mwh", "GBP/MWh", "Reserve Scarcity Price."),
        _f("replacement_price_gbp_mwh", "GBP/MWh", "Replacement price (used when no actions remain after flagging/tagging)."),
        _f("replacement_price_reference_volume_mwh", "MWh", "Replacement price reference volume."),
        Column("bsad_defaulted", pa.bool_(), True, "", "Whether Balancing Services Adjustment Data were defaulted."),
        _f("sell_price_adjustment_gbp_mwh", "GBP/MWh", "Sell price adjustment."),
        _f("buy_price_adjustment_gbp_mwh", "GBP/MWh", "Buy price adjustment."),
        _f("accepted_offer_volume_mwh", "MWh", "Total accepted offer volume."),
        _f("accepted_bid_volume_mwh", "MWh", "Total accepted bid volume."),
        _f("adjustment_sell_volume_mwh", "MWh", "Total adjustment sell volume."),
        _f("adjustment_buy_volume_mwh", "MWh", "Total adjustment buy volume."),
        _f("system_tagged_accepted_offer_volume_mwh", "MWh", "Total system-tagged accepted offer volume."),
        _f("system_tagged_accepted_bid_volume_mwh", "MWh", "Total system-tagged accepted bid volume."),
        _f("system_tagged_adjustment_sell_volume_mwh", "MWh", "Total system-tagged adjustment sell volume."),
        _f("system_tagged_adjustment_buy_volume_mwh", "MWh", "Total system-tagged adjustment buy volume."),
        Column("source_created_at_utc", TS, True, "UTC",
               "Elexon createdDateTime of the returned (latest) version; not the first publication time."),
    ) + PROVENANCE,
)

BOUNDARY_LIMITS = TableSpec(
    name="boundary_limits", source="neso:network-congestion",
    grain="data_date x publication_date x boundary x measure_type",
    primary_key=("data_date", "publication_date", "boundary", "measure_type"),
    event_date_column="data_date", half_hourly=False, complete_calendar=False,
    description="NESO Operational Transparency Forum weekly MW limits for major transmission boundaries (rolling six-month window forward and backward), every publication kept.",
    columns=(
        Column("data_date", pa.date32(), False, "", "Weekly label of the limit (Saturdays in 2026, Sundays from 2027-01-03, two irregular dates); not a settlement day."),
        Column("publication_date", pa.date32(), False, "", "NESO publication date (day precision only)."),
        Column("boundary", pa.string(), False, "", "Boundary name, e.g. B6; B4_B5_MIN is the minimum of B4 and B5."),
        Column("measure_type", pa.string(), False, "", "Source label kept verbatim: actual or forecast (NESO column suffix). An actual can be published before its week starts; publication timing is in information_class."),
        _f("limit_mw", "MW", "Boundary capability/limit. Not a measured flow, congestion volume or cost."),
        Column("historical_publication_after_data_date", pa.bool_(), False, "",
               "True when publication_date is after data_date (retrospective publication)."),
    ) + PROVENANCE,
)

CONSTRAINT_COSTS = TableSpec(
    name="constraint_costs", source="neso:constraint-breakdown",
    grain="date", primary_key=("date",),
    event_date_column="date", half_hourly=False, complete_calendar=False,
    description="NESO daily balancing costs and volumes for constraint management, by category.",
    columns=(
        Column("date", pa.date32(), False, "", "Calendar day as labelled by NESO."),
        Column("financial_year", pa.string(), False, "", "NESO financial-year file the row came from, e.g. 2025-2026."),
        _f("thermal_constraints_cost_gbp", "GBP", "Cost of actions for thermal (transmission) constraints."),
        _f("voltage_constraints_cost_gbp", "GBP", "Cost of actions for voltage constraints."),
        _f("increasing_system_inertia_cost_gbp", "GBP", "Cost of actions to increase system inertia."),
        _f("reducing_largest_loss_cost_gbp", "GBP", "Cost of actions to reduce the largest infeed/outfeed loss."),
        _f("thermal_constraints_volume_mwh", "MWh", "Volume of thermal-constraint actions (source sign convention)."),
        _f("voltage_constraints_volume_mwh", "MWh", "Volume of voltage-constraint actions."),
        _f("increasing_system_inertia_volume_mwh", "MWh", "Volume of inertia actions."),
        _f("reducing_largest_loss_volume_mwh", "MWh", "Volume of largest-loss actions."),
    ) + PROVENANCE,
)

WIND_FORECAST = TableSpec(
    name="wind_forecast", source="elexon:WINDFOR",
    grain="published_at_utc x start_time_utc (hourly target)",
    primary_key=("published_at_utc", "start_time_utc"),
    event_date_column="start_time_utc", half_hourly=False, complete_calendar=False,
    description="NESO national wind generation forecast vintages as published on BMRS, with publish time.",
    columns=(
        Column("published_at_utc", TS, False, "UTC", "BMRS publish time of this forecast vintage."),
        Column("start_time_utc", TS, False, "UTC", "Start of the forecast target hour."),
        _f("forecast_horizon_hours", "h", "start_time_utc minus published_at_utc; negative = target already started."),
        _f("generation_mw", "MW", "Forecast wind generation as published in WINDFOR. Not treated as comparable with "
                                  "FUELHH metered output; the gap is strongly associated with constraint volumes "
                                  "(data_quality.md)."),
    ) + PROVENANCE,
)

WIND_OUTTURN = TableSpec(
    name="wind_outturn", source="elexon:FUELHH",
    grain="settlement_date x settlement_period",
    primary_key=("settlement_date", "settlement_period"),
    event_date_column="settlement_date", half_hourly=True, complete_calendar=True,
    description="Half-hourly transmission-metered wind generation outturn (FUELHH, fuel type WIND).",
    columns=_SP + (
        Column("published_at_utc", TS, True, "UTC", "BMRS publish time of the outturn value."),
        _f("generation_mw", "MW", "Average metered wind generation over the period; excludes embedded wind."),
    ) + PROVENANCE,
)

DEMAND_FORECAST = TableSpec(
    name="demand_forecast", source="elexon:NDF",
    grain="published_at_utc x settlement_date x settlement_period",
    primary_key=("published_at_utc", "settlement_date", "settlement_period"),
    event_date_column="settlement_date", half_hourly=True, complete_calendar=False,
    description="NESO national demand forecast vintages (NDF) as published on BMRS, with publish time.",
    columns=_SP + (
        Column("published_at_utc", TS, False, "UTC", "BMRS publish time of this forecast vintage."),
        _f("forecast_horizon_hours", "h", "start_time_utc minus published_at_utc."),
        _f("demand_mw", "MW", "Forecast national demand."),
    ) + PROVENANCE,
)

DEMAND_OUTTURN = TableSpec(
    name="demand_outturn", source="elexon:INDO/ITSDO",
    grain="settlement_date x settlement_period",
    primary_key=("settlement_date", "settlement_period"),
    event_date_column="settlement_date", half_hourly=True, complete_calendar=True,
    description="Initial national and transmission-system demand outturn per settlement period.",
    columns=_SP + (
        Column("published_at_utc", TS, True, "UTC", "BMRS publish time of the initial outturn."),
        _f("initial_demand_outturn_mw", "MW", "Initial National Demand Outturn (INDO)."),
        _f("initial_transmission_system_demand_outturn_mw", "MW", "Initial Transmission System Demand Outturn (ITSDO)."),
    ) + PROVENANCE,
)

TABLES: dict[str, TableSpec] = {t.name: t for t in (
    SYSTEM_PRICES, BOUNDARY_LIMITS, CONSTRAINT_COSTS, WIND_FORECAST,
    WIND_OUTTURN, DEMAND_FORECAST, DEMAND_OUTTURN)}

def markdown_tables() -> str:
    """Column tables for docs/data_dictionary.md (kept in sync by tests)."""
    out = []
    for spec in TABLES.values():
        out += [f"### `{spec.name}`", "",
                f"{spec.description}  ",
                f"**Source:** `{spec.source}`; **Grain:** {spec.grain}; "
                f"**Primary key:** `{', '.join(spec.primary_key)}`", "",
                "| Column | Type | Unit | Description |", "|---|---|---|---|"]
        out += [f"| `{c.name}` | {c.type}{'' if c.nullable else ' (required)'} | {c.unit} | {c.description} |"
                for c in spec.columns]
        out.append("")
    return "\n".join(out)


# Backward-compatible column lists (v0.1 API).
PRICE_COLUMNS = SYSTEM_PRICES.column_names
BOUNDARY_COLUMNS = BOUNDARY_LIMITS.column_names

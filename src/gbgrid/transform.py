"""Normalise raw source records into fact-table rows at their native grain.

Rows are produced as plain dicts (ISO strings for times) and converted to typed
Arrow tables by :func:`to_arrow`. No function here joins tables of different
grains: that would destroy the temporal meaning of each source.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

import pyarrow as pa

from . import schemas as S

# Re-exported for backward compatibility with the v0.1 API.
PRICE_COLUMNS = S.PRICE_COLUMNS
BOUNDARY_COLUMNS = S.BOUNDARY_COLUMNS


@dataclass(frozen=True)
class Context:
    """Provenance shared by every row normalised from one raw snapshot."""
    retrieved_at_utc: str
    source_dataset: str
    source_snapshot: str
    partition: dict[str, str] = field(default_factory=dict)


# --------------------------------------------------------------------------- parsing
def iso_utc(s: str | None) -> str:
    if not s:
        raise ValueError("Timestamp is missing")
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("Naive timestamp is not accepted")
    return d.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def optional_iso_utc(s: str | None) -> str | None:
    return iso_utc(s) if s else None


def parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(iso_utc(s).replace("Z", "+00:00"))


def numeric(v: Any, field: str, thousands: bool = False) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise ValueError(f"Boolean is not numeric: {field}")
    if isinstance(v, str):
        v = v.strip().replace(",", "") if thousands else v.strip()
    n = float(v)
    if not math.isfinite(n):
        raise ValueError(f"Non-finite {field}")
    return n


def optional_bool(v: Any) -> bool | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    if str(v).strip().lower() in {"true", "t", "1", "y", "yes"}:
        return True
    if str(v).strip().lower() in {"false", "f", "0", "n", "no"}:
        return False
    raise ValueError(f"Not a boolean: {v!r}")


def settlement_key(source: dict) -> tuple[str, int]:
    d = date.fromisoformat(source["settlementDate"])
    period = int(source["settlementPeriod"])
    if not 1 <= period <= 50:
        raise ValueError("Invalid settlement period")
    return d.isoformat(), period


def horizon_hours(target_iso: str, published_iso: str) -> float:
    return (parse_utc(target_iso) - parse_utc(published_iso)).total_seconds() / 3600


def _prov(ctx: Context, info_class: str, available_at: str | None, basis: str) -> dict:
    return {"information_class": info_class, "available_at_utc": available_at,
            "available_at_basis": basis, "retrieved_at_utc": iso_utc(ctx.retrieved_at_utc),
            "source_dataset": ctx.source_dataset, "source_snapshot": ctx.source_snapshot}


def _in_publish_window(published_iso: str, ctx: Context) -> bool:
    """Keep rows published within the partition's UTC day [D, D+1) so that
    adjacent publish-date partitions can never contain the same vintage."""
    day = ctx.partition.get("publish_date")
    if not day:
        return True
    start = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    return start <= parse_utc(published_iso) < start + timedelta(days=1)


# --------------------------------------------------------------------------- record extraction
def elexon_records(pages: Iterable[Any]) -> list[dict]:
    out: list[dict] = []
    for page in pages:
        data = page.get("data") if isinstance(page, dict) else page
        if not isinstance(data, list):
            raise ValueError("Unexpected Elexon response shape: no 'data' list")
        out.extend(data)
    return out


def ckan_records(pages: Iterable[Any]) -> list[dict]:
    out: list[dict] = []
    for page in pages:
        if not page.get("success"):
            raise ValueError("CKAN response reports failure")
        out.extend(page["result"]["records"])
    return out


# --------------------------------------------------------------------------- normalisers
_PRICE_FIELDS = {
    "system_sell_price_gbp_mwh": "systemSellPrice",
    "system_buy_price_gbp_mwh": "systemBuyPrice",
    "net_imbalance_volume_mwh": "netImbalanceVolume",
    "reserve_scarcity_price_gbp_mwh": "reserveScarcityPrice",
    "replacement_price_gbp_mwh": "replacementPrice",
    "replacement_price_reference_volume_mwh": "replacementPriceReferenceVolume",
    "sell_price_adjustment_gbp_mwh": "sellPriceAdjustment",
    "buy_price_adjustment_gbp_mwh": "buyPriceAdjustment",
    "accepted_offer_volume_mwh": "totalAcceptedOfferVolume",
    "accepted_bid_volume_mwh": "totalAcceptedBidVolume",
    "adjustment_sell_volume_mwh": "totalAdjustmentSellVolume",
    "adjustment_buy_volume_mwh": "totalAdjustmentBuyVolume",
    "system_tagged_accepted_offer_volume_mwh": "totalSystemTaggedAcceptedOfferVolume",
    "system_tagged_accepted_bid_volume_mwh": "totalSystemTaggedAcceptedBidVolume",
    "system_tagged_adjustment_sell_volume_mwh": "totalSystemTaggedAdjustmentSellVolume",
    "system_tagged_adjustment_buy_volume_mwh": "totalSystemTaggedAdjustmentBuyVolume",
}


def normalise_system_prices(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        d, period = settlement_key(src)
        row = {"settlement_date": d, "settlement_period": period,
               "start_time_utc": iso_utc(src["startTime"])}
        row.update({col: numeric(src.get(key), key) for col, key in _PRICE_FIELDS.items()})
        row["price_derivation_code"] = src.get("priceDerivationCode")
        row["bsad_defaulted"] = optional_bool(src.get("bsadDefaulted"))
        row["source_created_at_utc"] = optional_iso_utc(src.get("createdDateTime"))
        row.update(_prov(ctx, S.EX_POST_REVISABLE, None, S.BASIS_UNKNOWN))
        rows.append(row)
    return rows


def _next_day_utc(d: date) -> str:
    # Conservative for a date-only field: never earlier than any time on that date,
    # whichever of UTC or Europe/London the date refers to.
    return datetime.combine(d + timedelta(days=1), datetime.min.time(), timezone.utc) \
        .isoformat().replace("+00:00", "Z")


def boundary_name(raw: str) -> str:
    return raw.replace("Min of B4 B5", "B4_B5_MIN").replace(" ", "_")


def normalise_boundary(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        pub = date.fromisoformat(src["Publication Date"])
        observed = date.fromisoformat(src["Data Date"])
        for key, value in src.items():
            if key.endswith("_Actual"):
                name, kind = key[:-len("_Actual")], "actual"
            elif key.endswith("_Forecast"):
                name, kind = key[:-len("_Forecast")], "forecast"
            else:
                continue
            n = numeric(value, key)
            if n is None:
                continue
            # The source label ("actual"/"forecast") is kept in measure_type. NESO publishes "actual"
            # values up to a few days BEFORE the week they describe; those are not forecasts, so they
            # get their own class (ex_ante_published) instead of forecast_published.
            if kind == "actual":
                info = S.EX_ANTE_PUBLISHED if pub < observed else S.EX_POST_REVISABLE
            elif pub < observed:
                info = S.FORECAST_PUBLISHED
            else:  # forecast (re)published on/after the date it describes
                info = S.UNKNOWN_ASOF
            rows.append({
                "data_date": observed.isoformat(), "publication_date": pub.isoformat(),
                "boundary": boundary_name(name), "measure_type": kind, "limit_mw": n,
                "historical_publication_after_data_date": pub > observed,
                **_prov(ctx, info, _next_day_utc(pub), S.BASIS_PUBLICATION_DATE),
            })
    return rows


_CONSTRAINT_FIELDS = {
    "thermal_constraints_cost_gbp": "Thermal constraints cost",
    "voltage_constraints_cost_gbp": "Voltage constraints cost",
    "increasing_system_inertia_cost_gbp": "Increasing system inertia cost",
    "reducing_largest_loss_cost_gbp": "Reducing largest loss cost",
    "thermal_constraints_volume_mwh": "Thermal constraints volume",
    "voltage_constraints_volume_mwh": "Voltage constraints volume",
    "increasing_system_inertia_volume_mwh": "Increasing system inertia volume",
    "reducing_largest_loss_volume_mwh": "Reducing largest loss volume",
}


def normalise_constraint_costs(records: list[dict], ctx: Context) -> list[dict]:
    fy = ctx.partition.get("financial_year", "")
    rows = []
    for src in records:
        clean = {k.strip(): v for k, v in src.items()}
        row = {"date": date.fromisoformat(str(clean["Date"])[:10]).isoformat(), "financial_year": fy}
        # Some NESO files type cost columns as text, sometimes with thousands separators.
        row.update({col: numeric(clean.get(key), key, thousands=True)
                    for col, key in _CONSTRAINT_FIELDS.items()})
        row.update(_prov(ctx, S.EX_POST_REVISABLE, None, S.BASIS_UNKNOWN))
        rows.append(row)
    return rows


def normalise_wind_forecast(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        if src.get("dataset", "WINDFOR") != "WINDFOR":
            continue
        published, start = iso_utc(src["publishTime"]), iso_utc(src["startTime"])
        if not _in_publish_window(published, ctx):
            continue
        rows.append({"published_at_utc": published, "start_time_utc": start,
                     "forecast_horizon_hours": horizon_hours(start, published),
                     "generation_mw": numeric(src.get("generation"), "generation"),
                     **_prov(ctx, S.FORECAST_PUBLISHED, published, S.BASIS_PUBLISH_TIME)})
    return rows


def normalise_wind_outturn(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        if src.get("fuelType") != "WIND":
            continue
        d, period = settlement_key(src)
        published = optional_iso_utc(src.get("publishTime"))
        rows.append({"settlement_date": d, "settlement_period": period,
                     "start_time_utc": iso_utc(src["startTime"]), "published_at_utc": published,
                     "generation_mw": numeric(src.get("generation"), "generation"),
                     **_prov(ctx, S.EX_POST_OBSERVATION, published,
                             S.BASIS_PUBLISH_TIME if published else S.BASIS_UNKNOWN)})
    return rows


def normalise_demand_forecast(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        if src.get("dataset", "NDF") != "NDF" or src.get("boundary", "N") != "N":
            continue
        published, start = iso_utc(src["publishTime"]), iso_utc(src["startTime"])
        if not _in_publish_window(published, ctx):
            continue
        d, period = settlement_key(src)
        rows.append({"settlement_date": d, "settlement_period": period, "start_time_utc": start,
                     "published_at_utc": published,
                     "forecast_horizon_hours": horizon_hours(start, published),
                     "demand_mw": numeric(src.get("demand"), "demand"),
                     **_prov(ctx, S.FORECAST_PUBLISHED, published, S.BASIS_PUBLISH_TIME)})
    return rows


def normalise_demand_outturn(records: list[dict], ctx: Context) -> list[dict]:
    rows = []
    for src in records:
        d, period = settlement_key(src)
        published = optional_iso_utc(src.get("publishTime"))
        rows.append({
            "settlement_date": d, "settlement_period": period,
            "start_time_utc": iso_utc(src["startTime"]), "published_at_utc": published,
            "initial_demand_outturn_mw": numeric(src.get("initialDemandOutturn"), "initialDemandOutturn"),
            "initial_transmission_system_demand_outturn_mw": numeric(
                src.get("initialTransmissionSystemDemandOutturn"), "initialTransmissionSystemDemandOutturn"),
            **_prov(ctx, S.EX_POST_OBSERVATION, published,
                    S.BASIS_PUBLISH_TIME if published else S.BASIS_UNKNOWN)})
    return rows


# --------------------------------------------------------------------------- v0.1 compatibility
def _legacy_ctx(snapshot: dict, default_source: str) -> Context:
    return Context(retrieved_at_utc=snapshot["retrieved_at_utc"],
                   source_dataset=snapshot.get("source_dataset", default_source),
                   source_snapshot=snapshot.get("source_snapshot", snapshot.get("source_url", "")),
                   partition=snapshot.get("partition", {}))


def normalise_price_records(snapshot: dict) -> list[dict]:
    return normalise_system_prices(snapshot["response"]["data"], _legacy_ctx(snapshot, "elexon:DISEBSP"))


def normalise_boundary_records(snapshot: dict) -> list[dict]:
    source = f"neso:{snapshot.get('source_resource_id', '')}"
    return normalise_boundary(snapshot["records"], _legacy_ctx(snapshot, source))


# --------------------------------------------------------------------------- typing
def _convert(value: Any, typ: pa.DataType) -> Any:
    if value is None:
        return None
    if pa.types.is_timestamp(typ):
        return value if isinstance(value, datetime) else parse_utc(value)
    if pa.types.is_date32(typ):
        return value if isinstance(value, date) else date.fromisoformat(value)
    if pa.types.is_integer(typ):
        return int(value)
    if pa.types.is_floating(typ):
        return float(value)
    return value


def to_arrow(rows: list[dict], spec: S.TableSpec) -> pa.Table:
    """Typed, primary-key-sorted Arrow table; fails on missing required values."""
    schema = spec.arrow_schema()
    typed = []
    for row in rows:
        out = {}
        for col in spec.columns:
            value = _convert(row.get(col.name), col.type)
            if value is None and not col.nullable:
                raise ValueError(f"{spec.name}: required column {col.name} is null")
            out[col.name] = value
        typed.append(out)
    typed.sort(key=lambda r: tuple(r[k] for k in spec.primary_key))
    return pa.Table.from_pylist(typed, schema=schema)

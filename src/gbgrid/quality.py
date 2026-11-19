"""Validation: fail closed on identity, calendar and timestamp errors; report
descriptive, non-causal quality indicators. Negative prices are never errors.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import Any

import pandas as pd
import pyarrow as pa

from . import schemas as S
from .settlement import date_range, period_start_utc, periods_in_day

PASS, WARN, FAIL, INFO = "pass", "warn", "fail", "info"


# --------------------------------------------------------------------------- v0.1 API
def assert_unique(rows, fields, name):
    keys = [tuple(row[k] for k in fields) for row in rows]
    duplicates = len(keys) - len(set(keys))
    if duplicates:
        raise ValueError(f"{name}: {duplicates} duplicate keys {fields}")


def audit(prices, boundaries):
    """Row-level audit of price and boundary rows (v0.1 interface, stricter)."""
    assert_unique(prices, ("settlement_date", "settlement_period"), "prices")
    assert_unique(prices, ("start_time_utc",), "prices UTC")
    assert_unique(boundaries, ("data_date", "publication_date", "boundary", "measure_type"), "boundary")
    dates = Counter(r["settlement_date"] for r in prices)
    # The number of periods must match *that date's* calendar (46/48/50), not any of them.
    bad_days = {d: n for d, n in dates.items() if n != periods_in_day(date.fromisoformat(str(d)))}
    if bad_days:
        raise ValueError(f"Incomplete/nonstandard settlement days: {bad_days}")
    for r in prices:
        if r["system_sell_price_gbp_mwh"] is None:
            raise ValueError("Missing settlement price")
    return {
        "price_periods": len(prices),
        "price_settlement_days": len(dates),
        "boundary_rows": len(boundaries),
        "boundary_retroactive_rows": sum(bool(r["historical_publication_after_data_date"]) for r in boundaries),
        "boundary_actual_rows": sum(r["measure_type"] == "actual" for r in boundaries),
        "boundary_forecast_rows": sum(r["measure_type"] == "forecast" for r in boundaries),
        "note": "NOT a point-in-time validated forecasting panel; historical source revisions "
                "and publication times are not fully known",
    }


# --------------------------------------------------------------------------- table validation
def _num_summary(series) -> dict[str, Any]:
    s = series.dropna()
    if s.empty:
        return {"non_null": 0}
    return {"non_null": int(s.size), "min": float(s.min()), "p50": float(s.median()),
            "max": float(s.max()), "negative": int((s < 0).sum())}


def validate_table(spec: S.TableSpec, table: pa.Table, window: tuple[date, date] | None = None,
                   allow_gaps: bool = False, notes: dict[str, int] | None = None) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, status: str, **detail: Any) -> None:
        checks.append({"name": name, "status": status, **({"detail": detail} if detail else {})})

    removed = (notes or {}).get("exact_duplicate_source_records_removed", 0)
    add("exact_duplicate_source_records_removed", WARN if removed else PASS, removed=removed,
        note="Rows identical in every column were dropped; conflicting duplicates are not.")

    df = table.to_pandas()
    n = len(df)
    add("schema", PASS if table.schema.equals(spec.arrow_schema(), check_metadata=False) else FAIL,
        columns=len(table.schema))
    add("non_empty", PASS if n else FAIL, rows=n)
    if n == 0:
        return _summary(spec, n, checks)

    nulls = {c.name: int(df[c.name].isna().sum()) for c in spec.columns if not c.nullable}
    bad = {k: v for k, v in nulls.items() if v}
    add("required_not_null", FAIL if bad else PASS, **({"nulls": bad} if bad else {}))

    dup = int(df.duplicated(list(spec.primary_key)).sum())
    add("primary_key_unique", FAIL if dup else PASS, key=list(spec.primary_key), duplicates=dup)

    missing = {c.name: int(df[c.name].isna().sum()) for c in spec.columns
               if c.nullable and int(df[c.name].isna().sum())}
    add("missing_values", INFO, **({"null_counts": missing} if missing else {"null_counts": {}}))

    classes = df["information_class"].value_counts().to_dict()
    invalid = set(classes) - set(S.INFORMATION_CLASSES)
    add("information_class", FAIL if invalid else PASS, counts={k: int(v) for k, v in classes.items()})
    unknown_basis = df["available_at_basis"] == S.BASIS_UNKNOWN
    inconsistent = int((unknown_basis != df["available_at_utc"].isna()).sum())
    add("availability_basis_consistent", FAIL if inconsistent else PASS, inconsistent_rows=inconsistent)

    if spec.half_hourly:
        _settlement_checks(spec, df, add)
    if window:
        _coverage(spec, df, window, allow_gaps, add)
    _specific(spec, df, add)

    numeric = {c.name: _num_summary(df[c.name]) for c in spec.columns if pa.types.is_floating(c.type)}
    add("numeric_summary", INFO, **numeric)
    return _summary(spec, n, checks)


def _summary(spec, n, checks):
    statuses = {c["status"] for c in checks}
    status = FAIL if FAIL in statuses else WARN if WARN in statuses else PASS
    return {"table": spec.name, "status": status, "rows": n, "checks": checks}


def _settlement_checks(spec, df, add) -> None:
    pairs = df[["settlement_date", "settlement_period"]].drop_duplicates()
    invalid, mismatched = [], 0
    expected = {}
    for d, p in pairs.itertuples(index=False):
        try:
            expected[(d, int(p))] = period_start_utc(d, int(p))
        except ValueError:
            invalid.append(f"{d}#{p}")
    add("settlement_period_valid", FAIL if invalid else PASS, invalid=invalid[:20])
    starts = [ts.to_pydatetime() for ts in df["start_time_utc"]]  # same result on pandas 2 and 3
    for d, p, s in zip(df["settlement_date"], df["settlement_period"], starts):
        exp = expected.get((d, int(p)))
        if exp is not None and exp != s:
            mismatched += 1
    add("utc_matches_gb_calendar", FAIL if mismatched else PASS, mismatched_rows=mismatched)
    if spec.complete_calendar:
        incomplete = {}
        for d, group in df.groupby("settlement_date")["settlement_period"]:
            want = set(range(1, periods_in_day(d) + 1))
            have = set(int(x) for x in group)
            if have != want:
                incomplete[str(d)] = {"expected": len(want), "missing": sorted(want - have)[:10],
                                      "unexpected": sorted(have - want)[:10]}
        add("settlement_day_complete", FAIL if incomplete else PASS,
            days=int(df["settlement_date"].nunique()), incomplete=dict(list(incomplete.items())[:20]))
        counts = Counter(periods_in_day(d) for d in df["settlement_date"].unique())
        add("dst_day_lengths", INFO, **{f"{k}_period_days": int(v) for k, v in sorted(counts.items())})


def _coverage(spec, df, window, allow_gaps, add) -> None:
    if spec.name == "boundary_limits":
        return  # weekly records on a rolling window; coverage is reported descriptively
    col = df[spec.event_date_column]
    present = set(col.dt.date if hasattr(col, "dt") else col)
    days = date_range(*window)
    gaps = [d.isoformat() for d in days if d not in present]
    status = PASS if not gaps else (WARN if allow_gaps or not spec.complete_calendar else FAIL)
    add("window_coverage", status, window=[window[0].isoformat(), window[1].isoformat()],
        days_expected=len(days), days_missing=len(gaps), missing=gaps[:31])


def suspect_drops(df, col: str, ratio: float = 0.25, floor_mw: float = 1000.0) -> dict:
    """Half-hours far below their neighbours: value < ratio x median of the two periods before
    and the two after, where that median exceeds floor_mw. Reported, never altered: such drops
    have coincided with late publication (a source incident), but a sharp real fall is possible."""
    s = df.sort_values("start_time_utc").reset_index(drop=True)
    v = s[col].astype(float)
    neighbours = pd.concat([v.shift(k) for k in (-2, -1, 1, 2)], axis=1).median(axis=1, skipna=True)
    flag = (neighbours > floor_mw) & (v < ratio * neighbours)
    hit = s[flag]
    lateness = (hit["published_at_utc"] - hit["start_time_utc"] - timedelta(minutes=30)).dt.total_seconds() / 3600
    return {"rows": int(flag.sum()), "rule": f"value < {ratio} x median of +/-2 neighbours, median > {floor_mw:.0f} MW",
            "examples": [f"{d}#{p}: {x:.0f} MW (neighbours {n:.0f}), published {h:.1f} h after period end"
                         for d, p, x, n, h in zip(hit["settlement_date"][:12], hit["settlement_period"][:12],
                                                  hit[col][:12], neighbours[flag][:12], lateness[:12])],
            "note": "Kept as published; exclude explicitly in analyses if appropriate and say so."}


def _specific(spec, df, add) -> None:
    if spec.name == "system_prices":
        both = df[["system_sell_price_gbp_mwh", "system_buy_price_gbp_mwh"]].dropna()
        differ = int((both.iloc[:, 0] - both.iloc[:, 1]).abs().gt(1e-9).sum())
        add("single_imbalance_price", WARN if differ else PASS, periods_where_ssp_ne_sbp=differ)
        p = df["system_sell_price_gbp_mwh"].dropna()
        add("price_extremes", INFO, negative_periods=int((p < 0).sum()), zero_periods=int((p == 0).sum()),
            periods_above_500=int((p > 500).sum()), periods_above_1000=int((p > 1000).sum()),
            note="Negative and extreme prices are valid observations, not errors.")
    if spec.name in ("wind_forecast", "demand_forecast"):
        h = df["forecast_horizon_hours"]
        add("forecast_horizons", INFO, vintages=int(df["published_at_utc"].nunique()),
            min_h=float(h.min()), max_h=float(h.max()), rows_target_already_started=int((h < 0).sum()),
            note="Rows with negative horizon must not be used as pre-delivery forecasts.")
    if spec.name in ("wind_outturn", "demand_outturn"):
        pub = df["published_at_utc"]
        end = df["start_time_utc"] + timedelta(minutes=30)
        early = int((pub < end).sum())
        add("published_after_period_end", WARN if early else PASS, rows_published_before_period_end=early)
        late = df[pub > end + timedelta(hours=2)]
        add("late_publication_over_2h", INFO, rows=int(len(late)),
            examples=[f"{d}#{p}" for d, p in zip(late["settlement_date"][:10], late["settlement_period"][:10])],
            note="Late-published outturns have coincided with implausible values; inspect, do not repair.")
    if spec.name == "wind_outturn":
        add("suspect_outturn_drops", INFO, **suspect_drops(df, "generation_mw"))
    if spec.name == "boundary_limits":
        add("boundary_publication", INFO, boundaries=sorted(df["boundary"].unique().tolist()),
            publication_dates=int(df["publication_date"].nunique()),
            retrospective_rows=int(df["historical_publication_after_data_date"].sum()),
            data_date_range=[str(df["data_date"].min()), str(df["data_date"].max())])
    if spec.name == "constraint_costs":
        days = sorted(df["date"].unique())
        internal = [d.isoformat() for d in date_range(days[0], days[-1]) if d not in set(days)]
        add("daily_continuity", WARN if internal else PASS, first=str(days[0]), last=str(days[-1]),
            missing_internal_days=internal[:31])

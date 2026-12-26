"""Point-in-time helpers that refuse to use information published after a decision time.

Every fact table has ``available_at_utc`` and ``available_at_basis``. By default only rows whose
availability rests on a source publish timestamp, or on a conservative bound derived from a
publication date, are accepted. Rows with unknown availability (for example latest-revision
settlement prices) are rejected unless the caller opts in explicitly, which makes the analysis
ex post.

What these helpers guarantee is consistency with the *source-reported* publication times. They do
not prove that a value equals the version that was visible at the time: data retrieved later can
include revisions the source made after publication (see ``GUARANTEE``).
"""
from __future__ import annotations

from typing import Iterable

import pandas as pd

from . import schemas as S
from .settlement import LONDON

STRICT_BASES = frozenset({S.BASIS_PUBLISH_TIME, S.BASIS_PUBLICATION_DATE})

PREDICTIVE, RETROSPECTIVE = "predictive", "retrospective"

GUARANTEE = ("Publication-time consistency: every selected vintage has a source-reported publication time at or "
             "before its decision time. Values are as retrieved (see *_retrieved_at_utc). They are not independently "
             "shown to equal the versions available at the historical decision time, because a source can revise "
             "or replace a vintage after publication.")


class LeakageError(ValueError):
    """Raised when a feature set contains information not available at decision time."""


def _ts(value) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        raise ValueError("decision times must be timezone-aware (UTC)")
    return ts.tz_convert("UTC")


def known_at(df: pd.DataFrame, decision_time, bases: Iterable[str] = STRICT_BASES) -> pd.DataFrame:
    """Rows whose source-reported availability is at or before ``decision_time``."""
    t = _ts(decision_time)
    ok = df["available_at_basis"].isin(set(bases)) & df["available_at_utc"].notna() \
        & (df["available_at_utc"] <= t)
    return df.loc[ok]


def assert_known_at(df: pd.DataFrame, decision_time, bases: Iterable[str] = STRICT_BASES) -> None:
    """Raise :class:`LeakageError` unless every row was available at ``decision_time``."""
    t = _ts(decision_time)
    bases = set(bases)
    unverifiable = ~df["available_at_basis"].isin(bases) | df["available_at_utc"].isna()
    if unverifiable.any():
        raise LeakageError(f"{int(unverifiable.sum())} rows have unverifiable availability "
                           f"(bases {sorted(df.loc[unverifiable, 'available_at_basis'].unique())})")
    late = df["available_at_utc"] > t
    if late.any():
        raise LeakageError(f"{int(late.sum())} rows became available after {t.isoformat()}")


def forecast_asof(forecasts: pd.DataFrame, targets: pd.DataFrame, target_col: str = "start_time_utc",
                  decision_col: str = "decision_time_utc", value_cols: Iterable[str] = (),
                  bases: Iterable[str] = STRICT_BASES) -> pd.DataFrame:
    """For each target row pick the latest forecast vintage available at its decision time.

    ``targets`` needs ``target_col`` and ``decision_col`` (UTC). ``forecasts`` needs
    ``target_col``, ``available_at_utc`` and ``available_at_basis``. Targets without
    an eligible vintage get missing values rather than a later (leaky) one.
    Low-level: it does not check decision times against target starts (see ``asof_features``).
    """
    bases = set(bases)
    f = forecasts.loc[forecasts["available_at_basis"].isin(bases) & forecasts["available_at_utc"].notna()]
    keep = [target_col, "available_at_utc", *value_cols]
    f = f[keep].rename(columns={"available_at_utc": "forecast_available_at_utc"})
    t = targets.assign(_row=range(len(targets)))
    # pandas 2.x merge_asof needs identical datetime resolutions on both sides (Parquet gives "us",
    # timestamps built in pandas are often "ns"): align the join keys on one unit.
    for frame, cols in ((f, (target_col, "forecast_available_at_utc")), (t, (target_col, decision_col))):
        for col in cols:
            if pd.api.types.is_datetime64_any_dtype(frame[col]):
                frame[col] = frame[col].dt.as_unit("ns")
    f = f.sort_values("forecast_available_at_utc", kind="stable")
    t = t.sort_values(decision_col, kind="stable")
    out = pd.merge_asof(t, f, left_on=decision_col, right_on="forecast_available_at_utc",
                        by=target_col, direction="backward", allow_exact_matches=True)
    if (out["forecast_available_at_utc"] > out[decision_col]).any():  # defensive invariant
        raise LeakageError("as-of join selected a vintage published after the decision time")
    out = out.sort_values("_row", kind="stable").drop(columns="_row")
    out.index = targets.index
    return out


#: Tables that may supply predictive features: forecast vintages with a source publish time.
#: ``key`` is how a target period maps onto the table's own target column.
FEATURE_SOURCES = {
    "wind_forecast": {"value": "generation_mw", "key": "hour"},        # WINDFOR: hourly targets
    "demand_forecast": {"value": "demand_mw", "key": "period"},        # NDF: settlement-period targets
}


def _quantiles(s: pd.Series) -> list | None:
    s = s.dropna()
    return [round(float(v), 2) for v in s.quantile([0.05, 0.5, 0.95])] if len(s) else None


def _check_targets(targets: pd.DataFrame, target_col: str, decision_col: str, mode: str) -> pd.Series:
    if mode not in (PREDICTIVE, RETROSPECTIVE):
        raise ValueError(f"mode must be {PREDICTIVE!r} or {RETROSPECTIVE!r}")
    for col in (target_col, decision_col):
        if col not in targets:
            raise ValueError(f"targets needs column {col!r}")
        if not pd.api.types.is_datetime64_any_dtype(targets[col]) or getattr(targets[col].dt, "tz", None) is None:
            raise ValueError(f"{col} must be a timezone-aware (UTC) datetime column")
        if targets[col].isna().any():
            raise ValueError(f"{col} has {int(targets[col].isna().sum())} missing values")
    late = targets[decision_col] >= targets[target_col]
    if mode == PREDICTIVE and late.any():
        first = targets.loc[late].iloc[0]
        raise ValueError(
            f"{int(late.sum())} target rows have {decision_col} at or after {target_col} (first: decision "
            f"{first[decision_col]} for a period starting {first[target_col]}). A predictive feature must be decided "
            f"before the period starts: move the decision time earlier or drop those rows. To study what had been "
            f"published by a later time, pass mode='retrospective'.")
    return late


def asof_features(targets: pd.DataFrame, sources: Iterable[str] = ("wind_forecast", "demand_forecast"),
                  data_dir=None, frames: dict | None = None, target_col: str = "start_time_utc",
                  decision_col: str = "decision_time_utc", mode: str = PREDICTIVE) -> tuple[pd.DataFrame, dict]:
    """Attach, to each target period, the latest forecast vintage available at its decision time.

    ``targets`` has one row per period, with ``target_col`` (UTC start of the period) and
    ``decision_col`` (UTC time the information set is frozen). Forecast tables are read from
    ``data_dir`` unless passed in ``frames``. Row order and index of ``targets`` are preserved.

    ``mode="predictive"`` (default) requires ``decision time < target start`` on every row and raises
    ``ValueError`` otherwise. ``mode="retrospective"`` accepts later decision times, for studying what
    had been published by a given moment; it is not pre-delivery prediction.

    Rules, enforced in both modes:

    * Only forecast tables (``FEATURE_SOURCES``) are accepted. Observations, settlement prices and
      constraint costs are ex-post outcomes and raise :class:`LeakageError`.
    * Only rows with ``information_class == "forecast_published"`` and an availability time from
      the source (``STRICT_BASES``) are eligible. Others are excluded and counted.
    * A vintage issued at or after the start of its target period is not a forecast of that period
      and is excluded.
    * Exact duplicate vintages are collapsed. Conflicting duplicates (same target and publication
      time, different values) raise ``ValueError``.
    * The chosen vintage is the latest with ``available_at_utc <= decision time``. Targets with no
      eligible vintage get missing values, never a later vintage.

    The guarantee is publication-time consistency, not historical version integrity (``GUARANTEE``).

    Returns ``(frame, report)``. For each source the frame gains ``<source>_value``,
    ``<source>_issued_at_utc``, ``<source>_available_at_utc``, ``<source>_retrieved_at_utc``,
    ``<source>_availability_basis`` and ``<source>_lead_hours`` (target start minus issue time;
    for hourly WINDFOR targets, from the start of the hour).
    """
    from .data import read  # local import keeps asof usable without the data module

    late = _check_targets(targets, target_col, decision_col, mode)
    # Work on UTC copies under internal names, so the caller's zones and column names cannot affect the join.
    utc = pd.DataFrame({"_target": targets[target_col].dt.tz_convert("UTC"),
                        "_decision": targets[decision_col].dt.tz_convert("UTC")})
    out = targets.copy()
    report: dict = {"mode": mode, "targets": int(len(targets)),
                    "decision_at_or_after_target_start": int(late.sum()), "guarantee": GUARANTEE, "sources": {}}
    for name in sources:
        if name not in FEATURE_SOURCES:
            raise LeakageError(f"{name!r} is not a forecast table; ex-post outcomes cannot be predictive "
                               f"features (allowed: {sorted(FEATURE_SOURCES)})")
        cfg = FEATURE_SOURCES[name]
        value = cfg["value"]
        if frames and name in frames:
            f = frames[name]
        else:
            # ``read`` filters on the table's event date: a London settlement date for NDF, a UTC date for
            # WINDFOR. In summer 23:00-24:00 UTC already belongs to the next settlement date.
            zone = LONDON if S.TABLES[name].event_date_column == "settlement_date" else "UTC"
            days = utc["_target"].dt.tz_convert(zone).dt.date
            bounds = {} if days.empty else {"start": days.min(), "end": days.max()}
            f = read(name, data_dir, **bounds,
                     columns=["start_time_utc", "published_at_utc", "available_at_utc", "available_at_basis",
                              "retrieved_at_utc", "information_class", value])
        key = f["start_time_utc"]
        eligible = (f["information_class"] == S.FORECAST_PUBLISHED) & f["available_at_basis"].isin(STRICT_BASES) \
            & f["available_at_utc"].notna()
        issued_late = eligible & (f["published_at_utc"] >= key)
        g = f.loc[eligible & ~issued_late].assign(
            _key=key.dt.tz_convert("UTC"), available_at_utc=f["available_at_utc"].dt.tz_convert("UTC"))
        ident = ["_key", "available_at_utc"]
        dup = g.duplicated(ident, keep=False)
        if dup.any():
            conflicting = g.loc[dup].groupby(ident)[value].nunique(dropna=False).gt(1)
            if conflicting.any():
                raise ValueError(f"{name}: {int(conflicting.sum())} target/publication-time pairs have conflicting "
                                 f"values; resolve the duplicates before building features")
        n_dup = int(g.duplicated(ident).sum())
        g = g.drop_duplicates(ident)
        t = utc.copy()
        t["_key"] = t["_target"].dt.floor("h") if cfg["key"] == "hour" else t["_target"]
        picked = forecast_asof(g, t, target_col="_key", decision_col="_decision",
                               value_cols=[value, "published_at_utc", "retrieved_at_utc", "available_at_basis"])
        chosen = picked["forecast_available_at_utc"].notna()
        if (picked.loc[chosen, "forecast_available_at_utc"] > picked.loc[chosen, "_decision"]).any():
            raise LeakageError(f"{name}: a selected vintage became available after its decision time")
        out[f"{name}_value"] = picked[value]
        out[f"{name}_issued_at_utc"] = picked["published_at_utc"]
        out[f"{name}_available_at_utc"] = picked["forecast_available_at_utc"]
        out[f"{name}_retrieved_at_utc"] = picked["retrieved_at_utc"]
        out[f"{name}_availability_basis"] = picked["available_at_basis"]
        lead = (t["_key"] - picked["published_at_utc"]).dt.total_seconds() / 3600
        out[f"{name}_lead_hours"] = lead
        report["sources"][name] = {
            "value_column": value, "target_alignment": cfg["key"],
            "rows_read": int(len(f)), "excluded_unverifiable_availability": int((~eligible).sum()),
            "excluded_issued_at_or_after_target_start": int(issued_late.sum()),
            "exact_duplicate_vintages_collapsed": n_dup,
            "targets_with_vintage": int(chosen.sum()),
            "coverage": round(float(chosen.mean()), 4) if len(chosen) else 0.0,
            "lead_hours_p5_p50_p95": _quantiles(lead),
            "retrieved_at_utc_range": [str(picked["retrieved_at_utc"].min()), str(picked["retrieved_at_utc"].max())]
            if chosen.any() else None,
        }
    report["leakage_check"] = "passed: every selected vintage was published at or before its decision time"
    return out, report

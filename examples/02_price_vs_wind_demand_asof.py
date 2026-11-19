"""Example 2 (Analysis B): renewable conditions and balancing outcomes, using only
forecast vintages published before a declared decision time.

Decision rule (declared, adjustable): forecasts known at 09:00 UTC on the day
before the settlement date. WINDFOR targets are hourly, so each half-hour uses
the forecast for the hour containing its start (an explicit alignment choice).

Comparability (see docs/data_quality.md):
* Demand: NDF and INDO share one definition (national demand incl. transmission
  losses, excl. station load, pumping and interconnectors), so NDF - INDO is a
  forecast error (against an *initial* outturn).
* Wind: WINDFOR and FUELHH are NOT treated as the same quantity. Their difference
  is reported as a "forecast-metered gap" and tested against NESO constraint
  volumes; it is not labelled forecast error (it may contain some, mixed with definitional differences).

Associations only; no causal claims.

    python examples/02_price_vs_wind_demand_asof.py --processed "$GBGRID_PROCESSED_DIR"
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from gbgrid.asof import forecast_asof
from gbgrid.data import read
from gbgrid.settlement import LONDON, periods_in_day

PRICE = "system_sell_price_gbp_mwh"
DECISION_HOUR_UTC = 9


def spearman(a: pd.Series, b: pd.Series) -> float:
    """Spearman rank correlation without scipy (Pearson on average ranks)."""
    pair = pd.concat([a, b], axis=1).dropna()
    return float(pair.iloc[:, 0].rank().corr(pair.iloc[:, 1].rank()))


def build_panel(processed=None) -> pd.DataFrame:
    prices = read("system_prices", processed)
    targets = prices[["settlement_date", "settlement_period", "start_time_utc",
                      PRICE, "net_imbalance_volume_mwh"]].copy()
    day = pd.to_datetime(targets["settlement_date"]).dt.tz_localize("UTC")
    targets["decision_time_utc"] = day - pd.Timedelta(days=1) + pd.Timedelta(hours=DECISION_HOUR_UTC)

    demand = forecast_asof(read("demand_forecast", processed), targets, value_cols=["demand_mw"])
    wind_targets = targets.assign(start_time_utc=targets["start_time_utc"].dt.floor("h"))
    wind = forecast_asof(read("wind_forecast", processed), wind_targets, value_cols=["generation_mw"])

    panel = targets.copy()
    # forecast_asof returns rows aligned to the targets' index, so assignment aligns
    # exactly and keeps the timezone-aware dtype even when no vintage qualifies.
    panel["demand_forecast_mw"] = demand["demand_mw"]
    panel["demand_forecast_published_utc"] = demand["forecast_available_at_utc"]
    panel["wind_forecast_mw"] = wind["generation_mw"]
    panel["wind_forecast_published_utc"] = wind["forecast_available_at_utc"]
    for col in ("wind_forecast_published_utc", "demand_forecast_published_utc"):
        known = panel[col].notna()
        assert (panel.loc[known, col] <= panel.loc[known, "decision_time_utc"]).all(), col
    key = ["settlement_date", "settlement_period"]
    out = read("wind_outturn", processed)[key + ["generation_mw"]]
    panel = panel.merge(out.rename(columns={"generation_mw": "wind_outturn_mw"}),
                        on=key, how="left", validate="one_to_one")
    dem = read("demand_outturn", processed)[key + ["initial_demand_outturn_mw"]]
    return panel.merge(dem, on=key, how="left", validate="one_to_one")


def by_wind_forecast_decile(panel: pd.DataFrame) -> pd.DataFrame:
    """Price distribution and negative-price share by decile of the as-of wind forecast."""
    u = panel.dropna(subset=["wind_forecast_mw"]).copy()
    u["decile"] = pd.qcut(u["wind_forecast_mw"], 10, labels=False) + 1
    g = u.groupby("decile")
    return pd.DataFrame({
        "periods": g.size(),
        "wind_forecast_gw_min": g["wind_forecast_mw"].min() / 1000,
        "wind_forecast_gw_max": g["wind_forecast_mw"].max() / 1000,
        "price_p10": g[PRICE].quantile(0.10), "price_p50": g[PRICE].median(),
        "price_p90": g[PRICE].quantile(0.90),
        "negative_share": g[PRICE].apply(lambda s: (s < 0).mean()),
        "abs_niv_p50_mwh": g["net_imbalance_volume_mwh"].apply(lambda s: s.abs().median()),
    })


def demand_forecast_error(panel: pd.DataFrame) -> dict:
    """NDF (as of D-1 09:00 UTC) minus INDO, both national demand under one definition."""
    u = panel.dropna(subset=["demand_forecast_mw", "initial_demand_outturn_mw"]).copy()
    u["err"] = u["demand_forecast_mw"] - u["initial_demand_outturn_mw"]
    u["month"] = pd.to_datetime(u["settlement_date"]).dt.to_period("M").astype(str)
    lead = (u["start_time_utc"] - u["demand_forecast_published_utc"]).dt.total_seconds() / 3600
    monthly = u.groupby("month")["err"].agg(
        periods="size", bias_mw="mean", mae_mw=lambda e: e.abs().mean(),
        p95_abs_mw=lambda e: e.abs().quantile(0.95))
    monthly["mape_pct"] = u.groupby("month").apply(
        lambda d: (d["err"].abs() / d["initial_demand_outturn_mw"]).mean() * 100, include_groups=False)
    return {
        "periods": int(len(u)),
        "lead_time_hours_p5_p50_p95": [round(float(x), 1) for x in lead.quantile([0.05, 0.5, 0.95])],
        "bias_mw": round(float(u["err"].mean()), 1), "mae_mw": round(float(u["err"].abs().mean()), 1),
        "mape_pct": round(float((u["err"].abs() / u["initial_demand_outturn_mw"]).mean() * 100), 2),
        "error_mw_p5_p50_p95": [round(float(x), 0) for x in u["err"].quantile([0.05, 0.5, 0.95])],
        "spearman_error_vs_niv": round(spearman(u["err"], u["net_imbalance_volume_mwh"]), 3),
        "monthly": monthly.round(2).reset_index().to_dict("records"),
        "caveat": "Outturn is the *initial* national demand (INDO), itself an operational-metering "
                  "estimate. Half-hours overlap in time and are not independent observations.",
    }


def wind_comparability(processed=None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Test whether WINDFOR and FUELHH wind describe the same quantity.

    Hourly: latest WINDFOR vintage published strictly before the target hour starts vs the
    mean of the two FUELHH half-hours in that hour (both required). Daily (Europe/London
    date): mean gap vs NESO thermal-constraint volume expressed as average MW (MWh / 24 h,
    or 23/25 h on clock-change days). If the gap were forecast error it should centre near
    zero at short lead times; if it reflects output removed by constraint actions it should
    track the constraint volume.
    """
    fc = read("wind_forecast", processed)
    fc = fc[fc["published_at_utc"] < fc["start_time_utc"]]
    fc = fc.sort_values("published_at_utc").groupby("start_time_utc").tail(1)
    ot = read("wind_outturn", processed)
    ot = ot.assign(hour=ot["start_time_utc"].dt.floor("h"))
    oth = ot.groupby("hour")["generation_mw"].agg(["mean", "size"])
    oth = oth[oth["size"] == 2]["mean"].rename("fuelhh_mw")
    h = fc.merge(oth, left_on="start_time_utc", right_index=True, how="inner")
    h = h.rename(columns={"generation_mw": "windfor_mw"})
    h["gap_mw"] = h["windfor_mw"] - h["fuelhh_mw"]
    h["lead_h"] = (h["start_time_utc"] - h["published_at_utc"]).dt.total_seconds() / 3600
    local = h["start_time_utc"].dt.tz_convert(LONDON)
    h["date"] = local.dt.date
    d = h.groupby("date").agg(windfor_mw=("windfor_mw", "mean"), fuelhh_mw=("fuelhh_mw", "mean"),
                              gap_mw=("gap_mw", "mean"), hours=("gap_mw", "size"))
    costs = read("constraint_costs", processed).set_index("date")
    d = d.join(costs[["thermal_constraints_volume_mwh", "thermal_constraints_cost_gbp"]], how="inner")
    day_hours = pd.Series([periods_in_day(x) / 2 for x in d.index], index=d.index)  # 23, 24 or 25
    d = d[d["hours"] >= day_hours - 1].copy()  # keep days with (almost) every hour matched
    d["thermal_reduction_mw"] = -d["thermal_constraints_volume_mwh"] / day_hours.reindex(d.index)
    x, y = d["thermal_reduction_mw"].to_numpy(float), d["gap_mw"].to_numpy(float)
    slope, intercept = np.polyfit(x, y, 1) if len(d) >= 10 else (np.nan, np.nan)
    resid = y - (slope * x + intercept) if len(d) >= 10 else np.array([])
    low = d["thermal_reduction_mw"] <= d["thermal_reduction_mw"].quantile(0.1)
    stats = {
        "hours_matched": int(len(h)), "days": int(len(d)),
        "lead_time_hours_p5_p50_p95": [round(float(v), 2) for v in h["lead_h"].quantile([0.05, 0.5, 0.95])],
        "hourly_gap_mw_mean": round(float(h["gap_mw"].mean()), 0),
        "hourly_gap_mw_p5_p50_p95": [round(float(v), 0) for v in h["gap_mw"].quantile([0.05, 0.5, 0.95])],
        "ratio_of_means_windfor_to_fuelhh": round(float(h["windfor_mw"].mean() / h["fuelhh_mw"].mean()), 3),
        "daily_corr_gap_vs_thermal_reduction": round(float(np.corrcoef(x, y)[0, 1]), 3) if len(d) > 2 else None,
        "daily_corr_gap_vs_fuelhh": round(float(d["gap_mw"].corr(d["fuelhh_mw"])), 3),
        "daily_ols_gap_on_thermal_reduction": {"slope": round(float(slope), 3),
                                               "intercept_mw": round(float(intercept), 0),
                                               "residual_sd_mw": round(float(resid.std(ddof=2)), 0)
                                               if resid.size > 2 else None},
        "gap_mw_on_lowest_decile_constraint_days": {
            "days": int(low.sum()), "thermal_reduction_mw_max": round(float(d.loc[low, "thermal_reduction_mw"].max()), 0),
            "median_gap_mw": round(float(d.loc[low, "gap_mw"].median()), 0)},
        "caveat": "Association only. Thermal-constraint volume covers all technologies and is net of actions "
                  "in both directions, so it is a proxy, not a measurement of wind curtailment. Curtailment or "
                  "redispatch is a plausible explanation of the gap, but it is not confirmed by source "
                  "definitions or unit-level reconciliation.",
    }
    return h, d, stats


def summarise(panel: pd.DataFrame) -> dict:
    usable = panel.dropna(subset=["wind_forecast_mw", "demand_forecast_mw"])
    result = {"periods": int(len(panel)), "periods_with_asof_forecasts": int(len(usable)),
              "decision_rule": f"D-1 {DECISION_HOUR_UTC:02d}:00 UTC"}
    if len(usable) < 30:
        result["note"] = "Too few periods for conditional summaries."
        return result
    usable = usable.assign(
        wind_tercile=pd.qcut(usable["wind_forecast_mw"], 3, labels=["low", "mid", "high"]),
        demand_tercile=pd.qcut(usable["demand_forecast_mw"], 3, labels=["low", "mid", "high"]))
    cells = usable.groupby(["wind_tercile", "demand_tercile"], observed=True)[PRICE].agg(
        periods="size", median="median", p90=lambda s: s.quantile(0.9),
        negative_share=lambda s: (s < 0).mean())
    result["price_by_forecast_wind_x_demand_tercile"] = {
        f"wind={w},demand={d}": {k: round(float(v), 3) for k, v in row.items()}
        for (w, d), row in cells.iterrows()}
    gap = (usable["wind_forecast_mw"] - usable["wind_outturn_mw"]).rename("windfor_minus_fuelhh_mw")
    result["ex_post"] = {
        "windfor_minus_fuelhh_gap_mw_p5_p50_p95": [round(float(x), 0) for x in gap.quantile([0.05, 0.5, 0.95])],
        "spearman_gap_vs_price": round(spearman(gap, usable[PRICE]), 3),
        "spearman_gap_vs_niv": round(spearman(gap, usable["net_imbalance_volume_mwh"]), 3),
        "caveat": "WINDFOR and FUELHH are not treated as comparable (see wind_comparability), so this gap "
                  "cannot be read as forecast error (it may contain some, mixed with definitional differences). "
                  "Rank correlations are descriptive, computed on overlapping "
                  "half-hours (not independent observations).",
    }
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", default=None)
    a = ap.parse_args()
    print(json.dumps(summarise(build_panel(a.processed)), indent=2))


if __name__ == "__main__":
    main()

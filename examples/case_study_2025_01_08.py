"""Case study: GB imbalance-price extremes on 8 January 2025, and what was known beforehand.

Shows the observed settlement day next to the national demand and wind forecasts that had been
published by three decision times. Descriptive only: it does not attribute causes.

    python examples/case_study_2025_01_08.py --data <release-or-build-folder> --out <dir> [--date 2025-01-08]

Writes <out>/case_study.png and <out>/case_study.json (every number quoted in the write-up).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from gbgrid.asof import asof_features
from gbgrid.data import read

PRICE = "system_sell_price_gbp_mwh"


def decision_times(day: date) -> dict[str, pd.Timestamp]:
    d = pd.Timestamp(day, tz="UTC")
    return {"D-1 09:00 UTC": d - pd.Timedelta(hours=15), "D 06:00 UTC": d + pd.Timedelta(hours=6),
            "D 12:00 UTC": d + pd.Timedelta(hours=12)}


def compute(data, day: date) -> tuple[pd.DataFrame, dict]:
    key = ["settlement_date", "settlement_period"]
    p = read("system_prices", data, start=day, end=day)
    obs = p[key + ["start_time_utc", PRICE, "net_imbalance_volume_mwh"]].copy()
    dem = read("demand_outturn", data, start=day, end=day)[key + ["initial_demand_outturn_mw"]]
    wind = read("wind_outturn", data, start=day, end=day)[key + ["generation_mw"]]
    obs = obs.merge(dem, on=key, how="left").merge(wind.rename(columns={"generation_mw": "wind_outturn_mw"}),
                                                   on=key, how="left").sort_values("start_time_utc")
    reports = {}
    for label, t in decision_times(day).items():
        # predictive: only periods that start after the decision time
        targets = obs.loc[obs["start_time_utc"] > t, ["start_time_utc"]].assign(decision_time_utc=t)
        feats, rep = asof_features(targets, data_dir=data)
        obs[f"ndf_mw | {label}"] = feats["demand_forecast_value"]
        obs[f"windfor_mw | {label}"] = feats["wind_forecast_value"]
        obs[f"ndf_issued | {label}"] = feats["demand_forecast_issued_at_utc"]
        reports[label] = {"periods_after_decision": int(len(targets)),
                          **{k: {kk: v[kk] for kk in ("targets_with_vintage", "coverage", "lead_hours_p5_p50_p95")}
                             for k, v in rep["sources"].items()}}

    s = obs[PRICE]
    spike = obs[s > 1000]
    peak = obs.loc[s.idxmax()] if len(obs) else None
    costs = read("constraint_costs", data)
    costs["date"] = pd.to_datetime(costs["date"]).dt.date
    today = costs[costs["date"] == day]
    rank = None
    if len(today):
        rank = int((costs["thermal_constraints_cost_gbp"] > today["thermal_constraints_cost_gbp"].iloc[0]).sum()) + 1
    neighbours = read("system_prices", data, start=day - timedelta(days=7), end=day + timedelta(days=7))
    daily_max = neighbours.groupby("settlement_date")[PRICE].max()

    def at(col_prefix: str, row) -> dict:
        return {lab: (None if pd.isna(row[f"{col_prefix} | {lab}"]) else round(float(row[f"{col_prefix} | {lab}"]), 0))
                for lab in decision_times(day)}

    summary = {
        "date": str(day), "periods": int(len(obs)),
        "price": {"min": float(s.min()), "median": round(float(s.median()), 2), "max": float(s.max()),
                  "periods_above_1000": spike["settlement_period"].astype(int).tolist(),
                  "values_above_1000": sorted(set(spike[PRICE].round(2).tolist()))},
        "niv_mwh_during_spike": {"min": float(spike["net_imbalance_volume_mwh"].min()) if len(spike) else None,
                                 "max": float(spike["net_imbalance_volume_mwh"].max()) if len(spike) else None},
        "daily_max_price_in_surrounding_fortnight": {str(k): float(v) for k, v in daily_max.items()},
        "peak_period": None if peak is None else {
            "settlement_period": int(peak["settlement_period"]), "start_time_utc": str(peak["start_time_utc"]),
            "price": float(peak[PRICE]), "initial_demand_outturn_mw": float(peak["initial_demand_outturn_mw"]),
            "wind_outturn_mw": float(peak["wind_outturn_mw"]),
            "ndf_mw_as_of": at("ndf_mw", peak), "windfor_mw_as_of": at("windfor_mw", peak)},
        "demand_outturn_max_mw": float(obs["initial_demand_outturn_mw"].max()),
        "wind_outturn_mw_min_max": [float(obs["wind_outturn_mw"].min()), float(obs["wind_outturn_mw"].max())],
        "forecast_coverage_by_decision_time": reports,
        "constraint_costs": None if not len(today) else {
            "thermal_gbp": float(today["thermal_constraints_cost_gbp"].iloc[0]),
            "voltage_gbp": float(today["voltage_constraints_cost_gbp"].iloc[0]),
            "thermal_rank_in_table": rank, "days_in_table": int(len(costs))},
        "notes": ["System prices, NIV and outturns are ex post: none was known at any of the decision times.",
                  "WINDFOR and FUELHH are not treated as comparable; they are plotted side by side, not differenced."],
    }
    return obs, summary


def figure(obs: pd.DataFrame, day: date, path: Path) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _figures as F
    plt = F.plt
    t = obs["start_time_utc"]
    labels = list(decision_times(day))
    colours = [F.BLUE, F.ORANGE, F.AQUA]
    fig, axes = plt.subplots(3, 1, figsize=(9, 8.2), sharex=True, facecolor=F.SURFACE,
                             gridspec_kw={"height_ratios": [3, 2.3, 2.3], "hspace": 0.4})
    for ax in axes:
        F._style(ax)
    a1, a2, a3 = axes
    a1.step(t, obs[PRICE], where="post", color=F.INK, lw=1.6)
    a1.axhline(0, color=F.INK_2, lw=0.8, ls=(0, (3, 3)))
    F._title(a1, f"System price, £/MWh (ex post), {day:%d %b %Y}")
    a2.plot(t, obs["initial_demand_outturn_mw"] / 1000, color=F.INK, lw=1.8, label="outturn (INDO, ex post)")
    a3.plot(t, obs["wind_outturn_mw"] / 1000, color=F.INK, lw=1.8, label="metered (FUELHH, ex post)")
    for lab, c in zip(labels, colours):
        a2.plot(t, obs[f"ndf_mw | {lab}"] / 1000, color=c, lw=1.4, label=f"forecast known at {lab}")
        a3.plot(t, obs[f"windfor_mw | {lab}"] / 1000, color=c, lw=1.4, label=f"WINDFOR known at {lab}")
    F._title(a2, "National demand, GW: day-ahead forecast vintages (NDF) vs initial outturn")
    F._title(a3, "Wind, GW: forecast vintages (WINDFOR) and metered output; not shown to be like-for-like")
    for ax in (a2, a3):
        F._headroom(ax, 0.35)
        ax.legend(frameon=True, facecolor=F.SURFACE, edgecolor="none", framealpha=0.92, fontsize=7.5,
                  labelcolor=F.INK_2, loc="upper left", ncol=2)
    a3.xaxis.set_major_formatter(F.mdates.DateFormatter("%H:%M"))
    a3.set_xlabel("UTC (settlement period start)", color=F.INK_2, fontsize=9)
    F._footer(fig, f"GB settlement day {day:%d %b %Y}. Forecasts selected with gbgrid.asof.asof_features "
                   f"(latest vintage available at each decision time). {F.ELEXON.format(year=day.year)}")
    F._save(fig, path)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, help="release or build folder")
    ap.add_argument("--out", required=True)
    ap.add_argument("--date", default="2025-01-08")
    a = ap.parse_args()
    day = date.fromisoformat(a.date)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    obs, summary = compute(a.data, day)
    figure(obs, day, out / "case_study.png")
    (out / "case_study.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(out / "case_study.json")


if __name__ == "__main__":
    main()

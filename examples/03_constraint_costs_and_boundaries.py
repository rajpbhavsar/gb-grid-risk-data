"""Example 3 (Analysis C): constraint costs and volumes (daily) and boundary limits
(weekly), each at its own grain.

* Daily: NESO constraint costs and volumes by category next to daily wind *energy*
  aggregated from half-hourly outturn (sum of MW x 0.5 h). Same grain, ex post, descriptive.
* Monthly: totals by category (costs are revisable, latest retrieval).
* Weekly: boundary limits. For each boundary and data date, compare the actual
  limit with the latest forecast published strictly before that date.
No values are spread onto half-hours. Boundary limits are transfer capabilities:
they are not flows, constraint costs or curtailment.

    python examples/03_constraint_costs_and_boundaries.py --processed "$GBGRID_PROCESSED_DIR"
"""
from __future__ import annotations

import argparse
import json

import pandas as pd

from gbgrid import schemas as S
from gbgrid.data import read


def spearman(a: pd.Series, b: pd.Series) -> float:
    """Spearman rank correlation without scipy (Pearson on average ranks)."""
    pair = pd.concat([a, b], axis=1).dropna()
    return float(pair.iloc[:, 0].rank().corr(pair.iloc[:, 1].rank()))


COST_COLS = ["thermal_constraints_cost_gbp", "voltage_constraints_cost_gbp",
             "increasing_system_inertia_cost_gbp", "reducing_largest_loss_cost_gbp"]
VOLUME_COLS = [c.replace("_cost_gbp", "_volume_mwh") for c in COST_COLS]


def daily_panel(processed=None) -> pd.DataFrame:
    costs = read("constraint_costs", processed)
    wind = read("wind_outturn", processed)
    energy = (wind.groupby("settlement_date")["generation_mw"].agg(["sum", "size"])
              .assign(wind_gwh=lambda d: d["sum"] * 0.5 / 1000, periods=lambda d: d["size"]))
    return costs.merge(energy[["wind_gwh", "periods"]], left_on="date", right_index=True, how="inner")


def daily(processed=None) -> dict:
    costs = read("constraint_costs", processed)
    merged = daily_panel(processed)
    total = costs[COST_COLS].sum()
    out = {"days_with_costs": int(len(costs)), "days_with_costs_and_wind": int(len(merged)),
           "date_range": [str(costs["date"].min()), str(costs["date"].max())],
           "total_cost_gbp_by_category": {k: round(float(v)) for k, v in total.items()},
           "total_volume_mwh_by_category": {k: round(float(v)) for k, v in costs[VOLUME_COLS].sum().items()},
           "thermal_share_of_total": round(float(total["thermal_constraints_cost_gbp"] / total.sum()), 3)
           if total.sum() else None,
           "daily_thermal_cost_gbp_p50_p95_max": [round(float(v)) for v in
                                                 costs["thermal_constraints_cost_gbp"].quantile([0.5, 0.95, 1.0])]}
    if len(merged) >= 10:
        out["spearman_daily_wind_gwh_vs_thermal_cost"] = round(
            spearman(merged["wind_gwh"], merged["thermal_constraints_cost_gbp"]), 3)
        out["spearman_daily_wind_gwh_vs_thermal_volume"] = round(
            spearman(merged["wind_gwh"], merged["thermal_constraints_volume_mwh"]), 3)
    out["caveat"] = ("Costs are national daily totals and revisable; association with wind is "
                     "descriptive and confounded (outages, demand, interconnector flows).")
    return out


def monthly_costs(processed=None) -> pd.DataFrame:
    c = read("constraint_costs", processed).copy()
    c["month"] = pd.to_datetime(c["date"]).dt.to_period("M").astype(str)
    g = c.groupby("month")
    out = g[COST_COLS + VOLUME_COLS].sum()
    out["days"] = g.size()
    return out


def boundary_pairs(processed=None) -> pd.DataFrame:
    b = read("boundary_limits", processed)
    actual = b[b["measure_type"] == "actual"].sort_values("publication_date") \
        .groupby(["boundary", "data_date"]).tail(1)  # latest published actual
    fc = b[(b["measure_type"] == "forecast") & (b["information_class"] == S.FORECAST_PUBLISHED)]
    fc = fc.sort_values("publication_date").groupby(["boundary", "data_date"]).tail(1)
    pair = actual.merge(fc, on=["boundary", "data_date"], suffixes=("_actual", "_forecast"))
    pair["gap_mw"] = pair["limit_mw_actual"] - pair["limit_mw_forecast"]
    pair["lead_days"] = (pd.to_datetime(pair["data_date"]) - pd.to_datetime(pair["publication_date_forecast"])).dt.days
    return pair


def weekly(processed=None) -> dict:
    b = read("boundary_limits", processed)
    pair = boundary_pairs(processed)
    summary = pair.groupby("boundary").agg(weeks=("gap_mw", "size"), median_gap_mw=("gap_mw", "median"),
                                           share_actual_below_forecast=("gap_mw", lambda s: (s < 0).mean()),
                                           median_lead_days=("lead_days", "median"))
    return {"rows": int(len(b)), "data_date_range": [str(b["data_date"].min()), str(b["data_date"].max())],
            "publication_date_range": [str(b["publication_date"].min()), str(b["publication_date"].max())],
            "information_class_counts": b["information_class"].value_counts().to_dict(),
            "pairs": int(len(pair)),
            "by_boundary": {k: {c: round(float(v), 3) for c, v in row.items()} for k, row in summary.iterrows()},
            "caveat": "Limits are capabilities, not flows or costs; forecasts published on/after the "
                      "data date are excluded (unknown_asof)."}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", default=None)
    a = ap.parse_args()
    print(json.dumps({"daily": daily(a.processed), "weekly": weekly(a.processed)}, indent=2, default=str))


if __name__ == "__main__":
    main()

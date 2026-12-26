"""Example 1 (Analysis A): distribution, tails, clustering, seasonality and volatility
of GB imbalance (system) prices.

Ex-post characterisation only: no model is fitted and nothing here is a forecast.
System prices are settlement prices, in the version Elexon returned at retrieval; the
settlement run behind each value is not identified. They are not prices anyone could
trade at in advance. Negative and extreme values are valid observations
and are never filtered.

    python examples/01_imbalance_price_extremes.py --processed "$GBGRID_PROCESSED_DIR" [--figure out.png]
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from gbgrid.data import read
from gbgrid.settlement import LONDON

PRICE = "system_sell_price_gbp_mwh"
THRESHOLDS_GBP = (200, 500, 1000)  # fixed, declared in advance; not tuned to the sample


def run_lengths(flags: pd.Series) -> list[int]:
    """Lengths of consecutive True runs in a chronologically ordered boolean series."""
    runs, n = [], 0
    for f in flags:
        if f:
            n += 1
        elif n:
            runs.append(n)
            n = 0
    if n:
        runs.append(n)
    return runs


def _contiguous(prices: pd.DataFrame) -> pd.DataFrame:
    p = prices.sort_values("start_time_utc")
    # Gaps would make "consecutive" runs meaningless; refuse rather than guess.
    steps = p["start_time_utc"].diff().dropna()
    if not (steps == pd.Timedelta(minutes=30)).all():
        raise ValueError("Price series has gaps; run-length statistics need a contiguous series")
    return p


def summarise(prices: pd.DataFrame) -> dict:
    p = _contiguous(prices)
    s = p[PRICE]
    q = s.quantile([0.01, 0.05, 0.5, 0.95, 0.99])
    p95 = q[0.95]
    high, neg = s > p95, s < 0
    share_high, share_neg = float(high.mean()), float(neg.mean())
    runs_high, runs_neg = run_lengths(high), run_lengths(neg)
    local_hour = p["start_time_utc"].dt.tz_convert(LONDON).dt.hour
    return {
        "periods": int(s.size),
        "window_utc": [str(p["start_time_utc"].min()), str(p["start_time_utc"].max())],
        "mean": round(float(s.mean()), 2), "std": round(float(s.std()), 2),
        "quantiles": {f"p{int(k * 100)}": round(float(v), 2) for k, v in q.items()},
        "min": float(s.min()), "max": float(s.max()),
        "negative_share": round(share_neg, 4), "zero_periods": int((s == 0).sum()),
        "periods_above_gbp": {str(t): int((s > t).sum()) for t in THRESHOLDS_GBP},
        "abs_change_p50_p95": [round(float(x), 2) for x in s.diff().abs().quantile([0.5, 0.95])],
        "above_p95": {"periods": int(high.sum()), "runs": len(runs_high),
                      "mean_run_length": round(float(np.mean(runs_high)), 2) if runs_high else None,
                      "max_run_length": max(runs_high) if runs_high else None,
                      # mean run length if exceedances were independent (geometric)
                      "independent_benchmark": round(1 / (1 - share_high), 2)},
        "negative": {"runs": len(runs_neg),
                     "mean_run_length": round(float(np.mean(runs_neg)), 2) if runs_neg else None,
                     "max_run_length": max(runs_neg) if runs_neg else None,
                     "independent_benchmark": round(1 / (1 - share_neg), 2) if share_neg < 1 else None},
        "lag1_autocorrelation": round(float(s.autocorr(1)), 3),
        "median_by_local_hour": {int(h): round(float(v), 1)
                                 for h, v in s.groupby(local_hour).median().items()},
        "caveat": "Descriptive sample statistics; clustering vs. the independence benchmark is "
                  "not a test and says nothing about causes.",
    }


def monthly(prices: pd.DataFrame) -> pd.DataFrame:
    """Per settlement month: distribution, extreme counts and volatility (|change| between periods)."""
    p = _contiguous(prices).copy()
    p["month"] = pd.to_datetime(p["settlement_date"]).dt.to_period("M").astype(str)
    p["abs_change"] = p[PRICE].diff().abs()
    g = p.groupby("month")[PRICE]
    out = pd.DataFrame({"periods": g.size(), "mean": g.mean(), "std": g.std(), "min": g.min(), "max": g.max()})
    for q in (0.05, 0.25, 0.5, 0.75, 0.95, 0.99):
        out[f"p{int(q * 100)}"] = g.quantile(q)
    out["negative_share"] = g.apply(lambda x: (x < 0).mean())
    for t in THRESHOLDS_GBP:
        out[f"periods_above_{t}"] = g.apply(lambda x, t=t: int((x > t).sum()))
    out["abs_change_p50"] = p.groupby("month")["abs_change"].median()
    out["abs_change_p95"] = p.groupby("month")["abs_change"].quantile(0.95)
    return out


def seasonal_hour_profile(prices: pd.DataFrame) -> pd.DataFrame:
    """Median price by local (Europe/London) hour of day and meteorological season."""
    p = prices.copy()
    local = p["start_time_utc"].dt.tz_convert(LONDON)
    season = local.dt.month.map({12: "DJF", 1: "DJF", 2: "DJF", 3: "MAM", 4: "MAM", 5: "MAM",
                                 6: "JJA", 7: "JJA", 8: "JJA", 9: "SON", 10: "SON", 11: "SON"})
    return p.groupby([season.rename("season"), local.dt.hour.rename("hour")])[PRICE].median().unstack(0)


def extremes(prices: pd.DataFrame, n: int = 10) -> dict:
    cols = ["settlement_date", "settlement_period", PRICE, "net_imbalance_volume_mwh"]
    p = prices[cols].copy()
    p["settlement_date"] = p["settlement_date"].astype(str)
    fmt = lambda d: [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}  # noqa: E731
                     for r in d.to_dict("records")]
    return {"highest": fmt(p.nlargest(n, PRICE)), "lowest": fmt(p.nsmallest(n, PRICE))}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", default=None)
    ap.add_argument("--figure", default=None, help="optional PNG path (write outside the repo for real data)")
    a = ap.parse_args()
    prices = read("system_prices", a.processed)
    print(json.dumps(summarise(prices), indent=2))
    if a.figure:
        from _figures import price_and_wind_figure
        price_and_wind_figure(prices, read("wind_outturn", a.processed), a.figure)


if __name__ == "__main__":
    main()

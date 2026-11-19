"""Run Analyses A, B and C on a validated build and write figures, statistics and a report.

    python examples/research_report.py --processed "$GBGRID_PROCESSED_DIR/calendar-2025" --out OUTDIR

Outputs (OUTDIR, keep it outside the repository for real data):
  figures/*.png   compact figures (150 dpi)
  summary.json    every statistic quoted in the report, computed from the build
  REPORT.md       one card per figure: source, period, units, method, numbers, limitation

The report states computed facts only. Interpretation belongs in docs/research_examples.md,
written after reviewing these numbers.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


A = _load("01_imbalance_price_extremes")
B = _load("02_price_vs_wind_demand_asof")
C = _load("03_constraint_costs_and_boundaries")
import _figures as F  # noqa: E402

from gbgrid.data import read  # noqa: E402


def _r(x, nd=1):
    return None if x is None or pd.isna(x) else round(float(x), nd)


def run(processed: Path, out: Path) -> dict:
    figs = out / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((processed / "manifest.json").read_text(encoding="utf-8"))
    prices = read("system_prices", processed)
    year = int(pd.to_datetime(prices["settlement_date"]).dt.year.mode()[0])
    period = f"{prices['settlement_date'].min()} to {prices['settlement_date'].max()} (GB settlement dates)"
    cards, summary = [], {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "processed": str(processed), "build_content_fingerprint": manifest.get("content_fingerprint"),
                          "build_code_version": (manifest.get("code") or {}).get("git_commit"),
                          "period": period}

    # ---- A: imbalance-price extremes --------------------------------------------------
    a = A.summarise(prices)
    m = A.monthly(prices)
    summary["A"] = {"overall": a, "monthly": m.round(3).reset_index().to_dict("records"),
                    "seasonal_hour_median": A.seasonal_hour_profile(prices).round(1).to_dict(),
                    "extremes": A.extremes(prices)}
    F.monthly_price_figure(m, year, figs / "A1_monthly_price_distribution.png")
    F.price_tail_figure(prices, year, figs / "A2_price_tails.png")
    hi_m, lo_m = m["p50"].idxmax(), m["p50"].idxmin()
    cards += [
        {"id": "A1", "file": "figures/A1_monthly_price_distribution.png",
         "title": "Imbalance price distribution and tail shares by month",
         "source": "Elexon DISEBSP system prices (`system_prices`)", "period": period,
         "units": "£/MWh; % of settlement periods",
         "method": "Monthly quantiles of the system price over all settlement periods; shares of periods "
                   "below £0 and above £200 (thresholds fixed in advance).",
         "numbers": [f"{a['periods']:,} periods; median £{a['quantiles']['p50']}/MWh, mean £{a['mean']}/MWh, "
                     f"min £{a['min']:.2f}, max £{a['max']:.2f}.",
                     f"Highest monthly median {hi_m} (£{m.loc[hi_m, 'p50']:.2f}); lowest {lo_m} (£{m.loc[lo_m, 'p50']:.2f}).",
                     f"Negative prices in {a['negative_share'] * 100:.2f}% of periods; above £200 in "
                     f"{a['periods_above_gbp']['200']:,} periods, above £500 in {a['periods_above_gbp']['500']:,}, "
                     f"above £1,000 in {a['periods_above_gbp']['1000']:,}.",
                     f"Volatility: median absolute change between consecutive periods £{a['abs_change_p50_p95'][0]}, "
                     f"95th percentile £{a['abs_change_p50_p95'][1]}."],
         "limitation": "Ex-post settlement prices (latest run at retrieval) under the single imbalance price; "
                       "not tradable prices and not a forecast. Monthly quantiles hide intra-month timing."},
        {"id": "A2", "file": "figures/A2_price_tails.png", "title": "Empirical upper and lower price tails",
         "source": "Elexon DISEBSP system prices", "period": period, "units": "£/MWh; share of periods (log scale)",
         "method": "Empirical exceedance (upper) and cumulative (negative) frequencies; no distribution fitted.",
         "numbers": [f"1st/5th/95th/99th percentiles: £{a['quantiles']['p1']}, £{a['quantiles']['p5']}, "
                     f"£{a['quantiles']['p95']}, £{a['quantiles']['p99']}.",
                     f"Periods above the sample 95th percentile form {a['above_p95']['runs']} runs, mean length "
                     f"{a['above_p95']['mean_run_length']} periods (independence benchmark "
                     f"{a['above_p95']['independent_benchmark']}); longest {a['above_p95']['max_run_length']}.",
                     f"Negative-price runs: {a['negative']['runs']}, mean length {a['negative']['mean_run_length']} "
                     f"(benchmark {a['negative']['independent_benchmark']}); longest {a['negative']['max_run_length']}.",
                     f"Lag-1 autocorrelation of the price: {a['lag1_autocorrelation']}."],
         "limitation": "One year is a short sample for tail behaviour; the independence benchmark is a "
                       "reference value, not a statistical test, and says nothing about causes."},
    ]

    # ---- B: renewable integration --------------------------------------------------------
    panel = B.build_panel(processed)
    dec = B.by_wind_forecast_decile(panel)
    dem = B.demand_forecast_error(panel)
    hourly, days, comp = B.wind_comparability(processed)
    summary["B"] = {"panel": B.summarise(panel), "by_wind_forecast_decile": dec.round(3).reset_index().to_dict("records"),
                    "demand_forecast_error": dem, "wind_comparability": comp,
                    "spearman_price_vs_asof_wind_forecast": _r(B.spearman(panel["wind_forecast_mw"], panel[B.PRICE]), 3),
                    "spearman_price_vs_wind_outturn": _r(B.spearman(panel["wind_outturn_mw"], panel[B.PRICE]), 3)}
    F.price_by_wind_decile_figure(dec, year, figs / "B1_price_by_wind_forecast_decile.png")
    F.wind_gap_vs_constraints_figure(days, comp, year, figs / "B2_wind_gap_vs_constraint_volume.png")
    F.demand_error_figure(dem["monthly"], year, figs / "B3_demand_forecast_error.png")
    ols = comp["daily_ols_gap_on_thermal_reduction"]
    cards += [
        {"id": "B1", "file": "figures/B1_price_by_wind_forecast_decile.png",
         "title": "Imbalance price by decile of the day-ahead wind forecast",
         "source": "Elexon WINDFOR vintages (`wind_forecast`) and DISEBSP (`system_prices`)", "period": period,
         "units": "£/MWh; % of periods; GW",
         "method": "For each settlement period, the latest WINDFOR vintage published at or before 09:00 UTC on the "
                   "previous day (gbgrid.asof.forecast_asof); periods grouped into deciles of that forecast.",
         "numbers": [f"Median price from £{dec['price_p50'].iloc[0]:.2f} (lowest decile) to £{dec['price_p50'].iloc[-1]:.2f} "
                     f"(highest); negative-price share from {dec['negative_share'].iloc[0] * 100:.2f}% to "
                     f"{dec['negative_share'].iloc[-1] * 100:.2f}%.",
                     f"Spearman rank correlation, price vs as-of wind forecast: {summary['B']['spearman_price_vs_asof_wind_forecast']}."],
         "limitation": "Association, not causation: wind, demand, interconnector flows and time of day co-vary. "
                       "WINDFOR is not treated as comparable with FUELHH outturn (see B2)."},
        {"id": "B2", "file": "figures/B2_wind_gap_vs_constraint_volume.png",
         "title": "Is WINDFOR comparable with FUELHH wind? Daily gap vs constraint volume",
         "source": "Elexon WINDFOR and FUELHH; NESO constraint breakdown (thermal volume)", "period": period,
         "units": "GW (daily mean)",
         "method": "Hourly: latest WINDFOR vintage published before the hour vs the mean of its two FUELHH "
                   "half-hours. Daily mean gap regressed on NESO thermal-constraint volume / hours in the day.",
         "numbers": [f"{comp['hours_matched']:,} hours; forecast lead time median {comp['lead_time_hours_p5_p50_p95'][1]} h.",
                     f"Mean hourly gap {comp['hourly_gap_mw_mean']:.0f} MW; WINDFOR/FUELHH ratio of means "
                     f"{comp['ratio_of_means_windfor_to_fuelhh']}.",
                     f"Daily correlation with constraint volume {comp['daily_corr_gap_vs_thermal_reduction']} "
                     f"(with FUELHH level {comp['daily_corr_gap_vs_fuelhh']}); OLS slope {ols['slope']}, intercept "
                     f"{ols['intercept_mw']:.0f} MW, residual SD {ols['residual_sd_mw']} MW over {comp['days']} days.",
                     f"Median gap on the {comp['gap_mw_on_lowest_decile_constraint_days']['days']} lowest-constraint days: "
                     f"{comp['gap_mw_on_lowest_decile_constraint_days']['median_gap_mw']:.0f} MW."],
         "limitation": comp["caveat"]},
        {"id": "B3", "file": "figures/B3_demand_forecast_error.png",
         "title": "Day-ahead national demand forecast error by month",
         "source": "Elexon NDF vintages (`demand_forecast`) and INDO (`demand_outturn`)", "period": period,
         "units": "MW",
         "method": "NDF vintage known at D-1 09:00 UTC minus initial national demand outturn, per settlement period.",
         "numbers": [f"{dem['periods']:,} periods; lead time median {dem['lead_time_hours_p5_p50_p95'][1]} h.",
                     f"Mean error {dem['bias_mw']} MW, MAE {dem['mae_mw']} MW, MAPE {dem['mape_pct']}%; "
                     f"5th/50th/95th percentile error {dem['error_mw_p5_p50_p95']} MW."],
         "limitation": dem["caveat"]},
    ]

    # ---- C: transmission constraints -----------------------------------------------------
    dly = C.daily(processed)
    mc = C.monthly_costs(processed)
    dpanel = C.daily_panel(processed)
    summary["C"] = {"daily": dly, "monthly": mc.round(0).reset_index().to_dict("records")}
    F.monthly_constraint_cost_figure(mc, year, figs / "C1_monthly_constraint_costs.png")
    F.wind_vs_thermal_cost_figure(dpanel, dly.get("spearman_daily_wind_gwh_vs_thermal_cost", float("nan")), year,
                                  figs / "C2_wind_vs_thermal_cost.png")
    tot = dly["total_cost_gbp_by_category"]
    cards += [
        {"id": "C1", "file": "figures/C1_monthly_constraint_costs.png", "title": "Constraint costs by month and category",
         "source": "NESO constraint breakdown (`constraint_costs`)", "period": f"{dly['date_range'][0]} to {dly['date_range'][1]}",
         "units": "£ million", "method": "Sum of daily costs per calendar month and category.",
         "numbers": [f"Total £{sum(tot.values()) / 1e6:,.0f}m over {dly['days_with_costs']} days; thermal "
                     f"{dly['thermal_share_of_total'] * 100:.1f}% of the total.",
                     f"Daily thermal cost median £{dly['daily_thermal_cost_gbp_p50_p95_max'][0] / 1e6:.2f}m, 95th "
                     f"percentile £{dly['daily_thermal_cost_gbp_p50_p95_max'][1] / 1e6:.2f}m, max "
                     f"£{dly['daily_thermal_cost_gbp_p50_p95_max'][2] / 1e6:.2f}m."],
         "limitation": "Latest revision at retrieval (historical availability unknown); national totals, no locational detail."},
        {"id": "C2", "file": "figures/C2_wind_vs_thermal_cost.png", "title": "Daily thermal constraint cost vs wind energy",
         "source": "NESO constraint breakdown; Elexon FUELHH wind", "period": period, "units": "GWh; £ million",
         "method": "Daily wind energy = sum of half-hourly FUELHH MW x 0.5 h on the same settlement date.",
         "numbers": [f"Spearman ρ (wind GWh, thermal cost) = {dly.get('spearman_daily_wind_gwh_vs_thermal_cost')}; "
                     f"(wind GWh, thermal volume) = {dly.get('spearman_daily_wind_gwh_vs_thermal_volume')}."],
         "limitation": dly["caveat"]},
    ]
    try:
        wk = C.weekly(processed)
        pairs = C.boundary_pairs(processed)
        top = pairs["boundary"].value_counts().head(4).index.tolist()
        summary["C"]["weekly_boundaries"] = wk
        if top:
            F.boundary_limits_figure(pairs, top, figs / "C3_boundary_limits.png")
            cards.append({
                "id": "C3", "file": "figures/C3_boundary_limits.png",
                "title": "Boundary limits: NESO actual vs latest pre-date forecast (source labels; 2026 rolling snapshot)",
                "source": "NESO network congestion data (`boundary_limits`)",
                "period": f"data dates {wk['data_date_range'][0]} to {wk['data_date_range'][1]} (rolling source window)",
                "units": "GW", "method": "Per boundary and weekly data date: latest published actual vs the latest "
                                         "forecast published strictly before the data date.",
                "numbers": [f"{wk['pairs']} actual/forecast pairs across {len(wk['by_boundary'])} boundaries; "
                            f"publications {wk['publication_date_range'][0]} to {wk['publication_date_range'][1]}."]
                           + [f"{b}: {v['weeks']:.0f} weeks, median actual − forecast {v['median_gap_mw']:.0f} MW"
                              for b, v in wk["by_boundary"].items() if b in top],
                "limitation": "Capabilities are not flows, costs or curtailment; publication dates have day precision; "
                              "history exists only for the source's rolling window."})
    except (KeyError, ValueError) as exc:  # boundary table absent from this build
        summary["C"]["weekly_boundaries_error"] = repr(exc)

    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    lines = ["# Research examples: computed results", "",
             f"- Build: `{processed}` (content fingerprint `{summary['build_content_fingerprint']}`, code "
             f"`{summary['build_code_version']}`)", f"- Generated: {summary['generated_utc']}", f"- Period: {period}",
             "- All numbers below are computed by `examples/research_report.py`; full detail in `summary.json`.", ""]
    for c in cards:
        lines += [f"## {c['id']}. {c['title']}", "", f"![{c['title']}]({c['file']})", "",
                  f"- **Source:** {c['source']}", f"- **Period:** {c['period']}", f"- **Units:** {c['units']}",
                  f"- **Method:** {c['method']}", "- **Numbers:**"] + [f"  - {n}" for n in c["numbers"]] + \
                 [f"- **Limitation:** {c['limitation']}", ""]
    (out / "REPORT.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--processed", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    run(Path(a.processed), Path(a.out))
    print(Path(a.out) / "REPORT.md")


if __name__ == "__main__":
    main()

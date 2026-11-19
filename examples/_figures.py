"""Shared matplotlib figures for the examples.

Style: one y-axis per panel (never dual axes), thin marks, recessive grid, text in ink
colours, categorical hues in fixed order (blue, orange, aqua: the three slots that are
CVD-validated for all pairs), single-hue blue ramp for distribution bands. Every figure
carries its data source and attribution in a footer line.
"""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from gbgrid.settlement import periods_in_day  # noqa: E402

SURFACE, INK, INK_2, MUTED, GRID, BASE = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
BLUE_150, BLUE_250 = "#b7d3f6", "#86b6ef"

ELEXON = "Contains BMRS data © Elexon Limited copyright and database right {year}."
NESO = "Supported by National Energy SO Open Data."


def _style(ax) -> None:
    ax.set_facecolor(SURFACE)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(colors=INK_2, labelsize=9)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(BASE)


def _title(ax, text: str) -> None:
    ax.set_title(text, loc="left", fontsize=10.5, color=INK)


def _footer(fig, text: str) -> None:
    # hangs below the figure edge; bbox_inches="tight" expands to include it, so it never hits axis labels
    fig.text(0.01, -0.01, text, fontsize=7.5, color=INK_2, va="top")


def _headroom(ax, frac: float = 0.22) -> None:
    """Extra space above the data so an in-axes legend never covers marks."""
    lo, hi = ax.get_ylim()
    ax.set_ylim(lo, hi + (hi - lo) * frac)


def _save(fig, path) -> None:
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)


def _new(rows: int = 1, height: float = 4.2, ratios=None):
    fig, axes = plt.subplots(rows, 1, figsize=(9, height), facecolor=SURFACE,
                             gridspec_kw={"height_ratios": ratios, "hspace": 0.45} if ratios else {"hspace": 0.45})
    axes = np.atleast_1d(axes)
    for ax in axes:
        _style(ax)
    return fig, axes


def _legend(ax, **kw) -> None:
    # opaque surface-coloured box so the legend never sits on top of data marks
    ax.legend(frameon=True, facecolor=SURFACE, edgecolor="none", framealpha=0.92, fontsize=8.5,
              labelcolor=INK_2, **kw)


# ---- pilot figure (README) -------------------------------------------------------------

def price_and_wind_figure(prices: pd.DataFrame, wind: pd.DataFrame, path: str) -> None:
    p = prices.sort_values("start_time_utc")
    w = wind.sort_values("start_time_utc")
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(9, 5.2), sharex=True, facecolor=SURFACE,
                                   gridspec_kw={"height_ratios": [3, 2], "hspace": 0.35})
    for ax in (ax1, ax2):
        _style(ax)
        for d in sorted(set(p["settlement_date"])):
            if periods_in_day(d) != 48:  # mark clock-change settlement days
                day = p[p["settlement_date"] == d]["start_time_utc"]
                ax.axvspan(day.min(), day.max() + pd.Timedelta(minutes=30), color=GRID, alpha=0.6, lw=0)
    ax1.plot(p["start_time_utc"], p["system_sell_price_gbp_mwh"], color=BLUE, lw=1.6)
    ax1.axhline(0, color=INK_2, lw=0.8, ls=(0, (3, 3)))
    _title(ax1, "GB imbalance (system) price, £/MWh: ex-post settlement value")
    ax2.plot(w["start_time_utc"], w["generation_mw"] / 1000, color=AQUA, lw=1.6)
    _title(ax2, "Transmission-metered wind outturn, GW (FUELHH)")
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    ax2.set_xlabel("UTC; shaded = clock-change settlement day", color=INK_2, fontsize=9)
    first, last = min(p["settlement_date"]), max(p["settlement_date"])
    _footer(fig, f"GB settlement dates {first:%d %b %Y} to {last:%d %b %Y}. {ELEXON.format(year=last.year)}")
    _save(fig, path)


# ---- Analysis A ------------------------------------------------------------------------

def monthly_price_figure(m: pd.DataFrame, year: int, path) -> None:
    x = np.arange(len(m))
    labels = [pd.Period(i).strftime("%b") for i in m.index]
    fig, (a1, a2) = _new(2, 6.0, [3, 2])
    a1.fill_between(x, m["p5"], m["p95"], color=BLUE_150, lw=0, label="5th–95th percentile")
    a1.fill_between(x, m["p25"], m["p75"], color=BLUE_250, lw=0, label="25th–75th percentile")
    a1.plot(x, m["p50"], color=BLUE, lw=2, marker="o", ms=4, label="median")
    a1.axhline(0, color=INK_2, lw=0.8, ls=(0, (3, 3)))
    _title(a1, "Imbalance price distribution by settlement month, £/MWh")
    _headroom(a1)
    _legend(a1, loc="upper right", ncol=3)
    w = 0.38
    a2.bar(x - w / 2 - 0.01, m["negative_share"] * 100, w, color=BLUE, label="price < £0")
    a2.bar(x + w / 2 + 0.01, m["periods_above_200"] / m["periods"] * 100, w, color=ORANGE, label="price > £200")
    _title(a2, "Share of settlement periods in each tail, %")
    _headroom(a2)
    _legend(a2, loc="upper right", ncol=2)
    for ax in (a1, a2):
        ax.set_xticks(x, labels)
        ax.set_xlim(-0.6, len(m) - 0.4)
    _footer(fig, f"GB settlement months {year}; ex-post DISEBSP (latest run at retrieval). {ELEXON.format(year=year)}")
    _save(fig, path)


def price_tail_figure(prices: pd.DataFrame, year: int, path) -> None:
    s = prices["system_sell_price_gbp_mwh"].to_numpy(float)
    n = s.size
    fig, (a1, a2) = _new(2, 6.0)
    up = np.sort(s[s > np.median(s)])
    a1.step(up, 1 - (np.arange(up.size) + np.sum(s <= np.median(s))) / n, where="post", color=BLUE, lw=1.8)
    a1.set_yscale("log")
    _title(a1, "Upper tail: share of periods with price above x (log scale)")
    a1.set_xlabel("x, £/MWh", color=INK_2, fontsize=9)
    neg = np.sort(s[s < 0])
    if neg.size:
        a2.step(neg, (np.arange(neg.size) + 1) / n, where="post", color=ORANGE, lw=1.8)
        a2.set_yscale("log")
    _title(a2, "Lower tail: share of periods with price at or below x < 0 (log scale)")
    a2.set_xlabel("x, £/MWh", color=INK_2, fontsize=9)
    _footer(fig, f"All {n:,} GB settlement periods of {year}; empirical (no fitted distribution). "
                 f"{ELEXON.format(year=year)}")
    _save(fig, path)


# ---- Analysis B ------------------------------------------------------------------------

def price_by_wind_decile_figure(t: pd.DataFrame, year: int, path) -> None:
    x = t.index.to_numpy()
    labels = [f"{lo:.1f}–{hi:.1f}" for lo, hi in zip(t["wind_forecast_gw_min"], t["wind_forecast_gw_max"])]
    fig, (a1, a2) = _new(2, 6.0, [3, 2])
    a1.fill_between(x, t["price_p10"], t["price_p90"], color=BLUE_150, lw=0, label="10th–90th percentile")
    a1.plot(x, t["price_p50"], color=BLUE, lw=2, marker="o", ms=4, label="median")
    a1.axhline(0, color=INK_2, lw=0.8, ls=(0, (3, 3)))
    _title(a1, "Imbalance price by decile of the day-ahead wind forecast, £/MWh")
    _headroom(a1)
    _legend(a1, loc="upper right", ncol=2)
    a2.bar(x, t["negative_share"] * 100, 0.75, color=BLUE)
    _title(a2, "Share of settlement periods with a negative price, %")
    for ax in (a1, a2):
        ax.set_xticks(x, labels, fontsize=8)
    a2.set_xlabel("Wind forecast decile range, GW (WINDFOR vintage known at D-1 09:00 UTC)", color=INK_2, fontsize=9)
    _footer(fig, f"GB settlement periods {year}. {ELEXON.format(year=year)}")
    _save(fig, path)


def wind_gap_vs_constraints_figure(d: pd.DataFrame, stats: dict, year: int, path) -> None:
    fig, (ax,) = _new(1, 5.2)
    x, y = d["thermal_reduction_mw"] / 1000, d["gap_mw"] / 1000
    ax.scatter(x, y, s=14, color=BLUE, alpha=0.7, edgecolor=SURFACE, linewidth=0.5, label="day")
    lim = [min(0, float(x.min()), float(y.min())) - 0.3, max(float(x.max()), float(y.max())) + 0.3]
    ax.plot(lim, lim, color=INK_2, lw=1, ls=(0, (3, 3)), label="gap = constraint volume")
    ols = stats["daily_ols_gap_on_thermal_reduction"]
    xs = np.array(lim)
    ax.plot(xs, ols["slope"] * xs + ols["intercept_mw"] / 1000, color=ORANGE, lw=1.8,
            label=f"least squares: slope {ols['slope']:.2f}, intercept {ols['intercept_mw'] / 1000:.2f} GW")
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_xlabel("NESO thermal-constraint volume removed, average GW over the day", color=INK_2, fontsize=9)
    ax.set_ylabel("WINDFOR minus FUELHH wind, GW", color=INK_2, fontsize=9)
    _title(ax, f"Daily wind forecast–metered gap vs constraint volume (r = {stats['daily_corr_gap_vs_thermal_reduction']:.2f}, "
               f"{stats['days']} days)")
    _legend(ax, loc="upper left")
    _footer(fig, f"{year}; latest WINDFOR vintage before each hour vs mean FUELHH wind. {ELEXON.format(year=year)} {NESO}")
    _save(fig, path)


def demand_error_figure(monthly: list[dict], year: int, path) -> None:
    m = pd.DataFrame(monthly)
    x = np.arange(len(m))
    labels = [pd.Period(i).strftime("%b") for i in m["month"]]
    fig, (ax,) = _new(1, 4.2)
    ax.plot(x, m["mae_mw"], color=BLUE, lw=2, marker="o", ms=4, label="mean absolute error")
    ax.plot(x, m["bias_mw"], color=ORANGE, lw=2, marker="o", ms=4, label="mean error (forecast − outturn)")
    ax.axhline(0, color=INK_2, lw=0.8, ls=(0, (3, 3)))
    ax.set_xticks(x, labels)
    _title(ax, "Day-ahead national demand forecast error by month, MW")
    _headroom(ax)
    _legend(ax, loc="upper right", ncol=2)
    _footer(fig, f"{year}; NDF vintage known at D-1 09:00 UTC vs initial national demand outturn (INDO). "
                 f"{ELEXON.format(year=year)}")
    _save(fig, path)


# ---- Analysis C ------------------------------------------------------------------------

def monthly_constraint_cost_figure(m: pd.DataFrame, year: int, path) -> None:
    x = np.arange(len(m))
    labels = [pd.Period(i).strftime("%b") for i in m.index]
    thermal = m["thermal_constraints_cost_gbp"] / 1e6
    voltage = m["voltage_constraints_cost_gbp"] / 1e6
    other = (m["increasing_system_inertia_cost_gbp"] + m["reducing_largest_loss_cost_gbp"]) / 1e6
    fig, (ax,) = _new(1, 4.4)
    ax.bar(x, thermal, 0.72, color=BLUE, edgecolor=SURFACE, linewidth=1, label="thermal")
    ax.bar(x, voltage, 0.72, bottom=thermal, color=ORANGE, edgecolor=SURFACE, linewidth=1, label="voltage")
    ax.bar(x, other, 0.72, bottom=thermal + voltage, color=AQUA, edgecolor=SURFACE, linewidth=1,
           label="inertia + largest loss")
    ax.set_xticks(x, labels)
    _title(ax, "NESO constraint costs by month and category, £ million")
    _headroom(ax, 0.25)
    _legend(ax, loc="upper right", ncol=3)
    _footer(fig, f"{year}; NESO constraint breakdown (latest revision at retrieval). {NESO}")
    _save(fig, path)


def wind_vs_thermal_cost_figure(d: pd.DataFrame, rho: float, year: int, path) -> None:
    fig, (ax,) = _new(1, 4.6)
    ax.scatter(d["wind_gwh"], d["thermal_constraints_cost_gbp"] / 1e6, s=14, color=BLUE, alpha=0.7,
               edgecolor=SURFACE, linewidth=0.5)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_xlabel("Daily transmission-metered wind energy, GWh (FUELHH)", color=INK_2, fontsize=9)
    ax.set_ylabel("Thermal constraint cost, £ million", color=INK_2, fontsize=9)
    _title(ax, f"Daily thermal constraint cost vs wind energy (Spearman ρ = {rho:.2f}, {len(d)} days)")
    _footer(fig, f"{year}. {ELEXON.format(year=year)} {NESO}")
    _save(fig, path)


def boundary_limits_figure(pairs: pd.DataFrame, boundaries: list[str], path) -> None:
    fig, axes = plt.subplots(len(boundaries), 1, figsize=(9, 1.9 * len(boundaries) + 0.6), sharex=True,
                             facecolor=SURFACE, gridspec_kw={"hspace": 0.55})
    axes = np.atleast_1d(axes)
    for ax, name in zip(axes, boundaries):
        _style(ax)
        p = pairs[pairs["boundary"] == name].sort_values("data_date")
        dates = pd.to_datetime(p["data_date"])
        ax.plot(dates, p["limit_mw_forecast"] / 1000, color=ORANGE, lw=1.6, marker="o", ms=3,
                label="latest forecast published before the data date")
        ax.plot(dates, p["limit_mw_actual"] / 1000, color=BLUE, lw=1.6, marker="o", ms=3, label="actual (latest published)")
        _title(ax, f"{name}: boundary capability, GW")
    _legend(axes[0], loc="lower left", bbox_to_anchor=(0, 1.18), ncol=2)
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    d0, d1 = pairs["data_date"].min(), pairs["data_date"].max()
    _footer(fig, f"Weekly data dates {d0} to {d1}; limits are capabilities, not flows. {NESO}")
    _save(fig, path)

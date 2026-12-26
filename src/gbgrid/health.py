"""Static dataset health summary (Markdown) for a build or release folder.

    gbgrid health <folder> [--out DATASET_HEALTH.md]

Reads ``manifest.json``, ``validation_report.json`` and the Parquet files. Nothing is fetched.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .schemas import TABLES

FORECASTS = ("wind_forecast", "demand_forecast")

LIMITATIONS = [
    "`system_prices` and `constraint_costs` are the versions the sources returned at retrieval; the settlement run "
    "behind each price is not identified. When each value was first "
    "published is unknown, so they are outcomes or descriptors, not decision-time features.",
    "System imbalance prices are settlement prices, not prices anyone could trade at in advance.",
    "`wind_forecast` (WINDFOR) and `wind_outturn` (FUELHH) are not treated as comparable. Their gap is strongly "
    "associated with NESO constraint volumes and may mix forecast error with definitional differences, so it is "
    "not read as forecast error.",
    "`boundary_limits` is a rolling NESO snapshot (one retrieval). Its data dates are not historical coverage "
    "of the build window, and limits are capabilities, not flows or costs.",
    "Revisions between settlement runs have not been measured; that needs repeated snapshots.",
    "Source anomalies are kept as published and listed in `docs/data_quality.md`. Nothing is interpolated.",
]


def _checks(report: dict, table: str) -> dict[str, dict]:
    for r in report["reports"]:
        if r["table"] == table:
            return {c["name"]: c for c in r["checks"]}
    return {}


def _mmm(s: pd.Series) -> str:
    """min / median / max of counts, or 'none' for an empty series."""
    return "none" if s.empty else f"{int(s.min())} / {int(s.median())} / {int(s.max())}"


def _day(x: Any) -> str:
    return str(x.date() if hasattr(x, "hour") else x)


def health_markdown(folder: str | Path) -> str:
    base = Path(folder)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((base / "validation_report.json").read_text(encoding="utf-8"))
    params = manifest.get("parameters", {})
    rolling = set(params.get("full_range") or [])
    files: dict[str, list[dict]] = {}
    for f in manifest["files"]:
        files.setdefault(f["table"], []).append(f)

    lines = [f"# Dataset health: {base.name}", "",
             f"- Build window: {params.get('start')} to {params.get('end')}"
             + (f"; rolling-source tables built over every archived date: {', '.join(sorted(rolling))}" if rolling else ""),
             f"- Built {manifest.get('built_at_utc')} with gbgrid {manifest.get('code', {}).get('gbgrid_version')} "
             f"(code `{str(manifest.get('code', {}).get('git_commit'))[:12]}`)",
             f"- Content fingerprint `{manifest.get('content_fingerprint')}`", "",
             "## Validation", "",
             "| Table | Status | Rows | Checks flagged (warn/fail) |", "|---|---|---|---|"]
    for r in report["reports"]:
        flagged = [c["name"] for c in r["checks"] if c["status"] in ("warn", "fail")]
        lines.append(f"| `{r['table']}` | {r['status']} | {r['rows']:,} | {', '.join(flagged) or 'none'} |")

    lines += ["", "## Coverage by table and year", "",
              "| Table | Kind | Year file | Rows | First event | Last event | Last retrieval |",
              "|---|---|---|---|---|---|---|"]
    for t in sorted(files):
        spec = TABLES[t]
        for f in sorted(files[t], key=lambda x: x["path"]):
            tab = pq.read_table(base / f["path"], columns=[spec.event_date_column, "retrieved_at_utc"])
            ev = tab.column(spec.event_date_column)
            kind = "rolling snapshot" if t in rolling else "historical"
            lines.append(f"| `{t}` | {kind} | {Path(f['path']).stem.rsplit('_', 1)[1]} | {f['rows']:,} | "
                         f"{_day(pc.min(ev).as_py())} | {_day(pc.max(ev).as_py())} | "
                         f"{_day(pc.max(tab.column('retrieved_at_utc')).as_py())} |")

    lines += ["", "## Missing observations", ""]
    for t in sorted(files):
        c = _checks(report, t)
        if t in rolling:
            lines.append(f"- `{t}`: not assessed against the window (rolling source).")
            continue
        cov = c.get("window_coverage", {}).get("detail", {})
        inc = c.get("settlement_day_complete", {}).get("detail", {}).get("incomplete", {})
        msg = f"{cov.get('days_missing', 'n/a')} of {cov.get('days_expected', 'n/a')} days missing"
        if cov.get("missing"):
            msg += f" ({', '.join(cov['missing'][:10])})"
        if "settlement_day_complete" in c:
            msg += f"; incomplete settlement days: {len(inc)}"
        lines.append(f"- `{t}`: {msg}.")

    lines += ["", "## Duplicate handling", "",
              "Rows identical in every column are dropped and counted. Rows that share a primary key but differ "
              "fail the build. Counts for this build:", ""]
    for t in sorted(files):
        removed = _checks(report, t).get("exact_duplicate_source_records_removed", {}).get("detail", {}).get("removed")
        lines.append(f"- `{t}`: {removed if removed is not None else 'n/a'} exact duplicates removed; "
                     f"primary key unique: {_checks(report, t).get('primary_key_unique', {}).get('status', 'n/a')}.")

    lines += ["", "## Forecast vintage coverage", "",
              "| Table | Vintages | Vintages per publish day (min / median / max) | Pre-delivery vintages per "
              "target (min / median / max) | Rows issued at or after target start |",
              "|---|---|---|---|---|"]
    for t in FORECASTS:
        if t not in files:
            continue
        df = pd.concat([pq.read_table(base / f["path"], columns=["published_at_utc", "start_time_utc"]).to_pandas()
                        for f in files[t]], ignore_index=True)
        per_day = df.drop_duplicates("published_at_utc")["published_at_utc"].dt.date.value_counts()
        pre = df[df["published_at_utc"] < df["start_time_utc"]].groupby("start_time_utc").size()
        late = int((df["published_at_utc"] >= df["start_time_utc"]).sum())
        lines.append(f"| `{t}` | {df['published_at_utc'].nunique():,} | {_mmm(per_day)} | {_mmm(pre)} | {late:,} |")

    flags = []
    for t in sorted(files):
        c = _checks(report, t)
        for name in ("late_publication_over_2h", "suspect_outturn_drops"):
            d = c.get(name, {}).get("detail", {})
            if d.get("rows"):
                flags.append(f"- `{t}` {name}: {d['rows']} rows ({'; '.join(d.get('examples', [])[:4])}).")
    if flags:
        lines += ["", "## Flagged source values (kept as published)", "", *flags]

    lines += ["", "## Known limitations", "", *[f"- {x}" for x in LIMITATIONS], ""]
    return "\n".join(lines)

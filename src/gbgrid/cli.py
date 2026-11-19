"""Command-line interface.

``fetch`` needs HTTPS access; ``build``, ``verify`` and ``release`` work offline.
Exit status: 0 success, 1 fetch failures, 2 validation/verification failure.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from . import __version__
from .config import Paths
from .io import checksum, write_json
from .logs import setup_logging
from .manifest import SOURCES, build_manifest, verify, write_manifest
from .pipeline import DATASETS, fetch_dataset, load_table, resolve, write_table_files
from .quality import FAIL, validate_table
from .health import health_markdown
from .release import pack_folder, pack_raw, write_platform_files
from .schemas import TABLES

REPO_ROOT = Path(__file__).resolve().parents[2]


def _date(s: str) -> date:
    return date.fromisoformat(s)


def _paths(a) -> Paths:
    env = dict(os.environ)
    if getattr(a, "raw_dir", None):
        env["GBGRID_RAW_DIR"] = a.raw_dir
    if getattr(a, "out_dir", None):
        env["GBGRID_PROCESSED_DIR"] = a.out_dir
    return Paths.from_env(env=env)


def cmd_fetch(a) -> int:
    paths = _paths(a)
    failures = 0
    for name in resolve(a.datasets):
        report = fetch_dataset(name, a.start, a.end, paths, refresh=a.refresh,
                               max_partitions=a.max_partitions)
        failures += len(report["failed"])
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}))
    return 1 if failures else 0


def render_validation_markdown(reports: list[dict], params: dict) -> str:
    lines = ["# Validation report", "",
             f"- Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
             f"- gbgrid version: {__version__}",
             f"- Parameters: `{json.dumps(params)}`", "",
             "| Table | Status | Rows | Failed / warned checks |", "|---|---|---|---|"]
    for r in reports:
        flagged = [c["name"] for c in r["checks"] if c["status"] in ("fail", "warn")]
        lines.append(f"| {r['table']} | **{r['status']}** | {r['rows']} | {', '.join(flagged) or '-'} |")
    for r in reports:
        lines += ["", f"## {r['table']}", "", "| Check | Status | Detail |", "|---|---|---|"]
        for c in r["checks"]:
            detail = json.dumps(c.get("detail", {}), default=str)
            if len(detail) > 600:
                detail = detail[:600] + " …"
            lines.append(f"| {c['name']} | {c['status']} | `{detail}` |")
    return "\n".join(lines) + "\n"


def cmd_build(a, parser) -> int:
    paths = _paths(a)
    out = Path(a.out_dir) if a.out_dir else paths.processed
    names = resolve(a.datasets)
    window = (a.start, a.end) if a.start and a.end else None
    full_range = resolve(a.full_range) if a.full_range else []
    unknown = sorted(set(full_range) - set(names))
    if unknown:
        parser.error(f"--full-range datasets must also be built: {unknown}")
    files, inputs, reports = [], {}, []
    for name in names:
        # rolling-window sources can be built over everything archived, ignoring --start/--end
        start, end, win = (None, None, None) if name in full_range else (a.start, a.end, window)
        table, used, notes = load_table(name, paths.raw, start, end, a.asof)
        if not used:
            continue
        report = validate_table(TABLES[name], table, win, allow_gaps=a.allow_gaps, notes=notes)
        reports.append(report)
        inputs[name] = used
        files += write_table_files(table, TABLES[name], out, a.format)
    if not reports:
        parser.error("No raw snapshots found. Fetch at least one source first.")
    params = {"datasets": [r["table"] for r in reports], "start": a.start and a.start.isoformat(),
              "end": a.end and a.end.isoformat(), "full_range": full_range, "asof": a.asof,
              "format": a.format, "allow_gaps": a.allow_gaps}
    write_json(out / "validation_report.json", {"parameters": params, "reports": reports})
    (out / "validation_report.md").write_text(render_validation_markdown(reports, params), encoding="utf-8")
    manifest = build_manifest(files, inputs, reports, params)
    print(write_manifest(out, manifest))
    print(json.dumps({r["table"]: {"status": r["status"], "rows": r["rows"]} for r in reports}, indent=2))
    failed = [r["table"] for r in reports if r["status"] == FAIL]
    if failed:
        print(f"VALIDATION FAILED: {failed} (see {out / 'validation_report.md'})", file=sys.stderr)
        return 2
    return 0


def cmd_verify(a) -> int:
    problems = verify(a.manifest)
    for p in problems:
        print(p, file=sys.stderr)
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 2 if problems else 0


def cmd_release(a) -> int:
    paths = _paths(a)
    processed = Path(a.processed) if a.processed else paths.processed
    root = Path(a.release_root) if a.release_root else paths.release
    problems = verify(processed / "manifest.json")
    report = json.loads((processed / "validation_report.json").read_text(encoding="utf-8"))
    failed = [r["table"] for r in report["reports"] if r["status"] == FAIL]
    if problems or failed:
        print(f"Refusing to package: problems={problems} failed_validation={failed}", file=sys.stderr)
        return 2
    source = source_checkout()
    if source is None:
        print("Refusing to package: the release copies docs/ and CITATION.cff from a source checkout; "
              "run `gbgrid release` from the repository root (or an editable install).", file=sys.stderr)
        return 2
    manifest = json.loads((processed / "manifest.json").read_text(encoding="utf-8"))
    name = release_name(manifest, a.version)
    dest = root / name
    raw_path = root / f"{name}-raw.tar.gz"
    meta_dir = root / f"{name}-publication"
    for p in (dest, raw_path, meta_dir):
        if p.exists():
            print(f"Refusing to overwrite existing release artifact {p}", file=sys.stderr)
            return 2
    # 1. data-only folder: tables, manifest, validation report, compact docs
    dest.mkdir(parents=True)
    for f in manifest["files"]:
        (dest / f["path"]).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(processed / f["path"], dest / f["path"])
    for extra in ("manifest.json", "validation_report.json", "validation_report.md"):
        shutil.copy2(processed / extra, dest / extra)
    (dest / "docs").mkdir()
    for doc in RELEASE_DOCS:
        shutil.copy2(source / "docs" / doc, dest / "docs" / doc)
    shutil.copy2(source / "CITATION.cff", dest / "CITATION.cff")
    year = datetime.now(timezone.utc).year
    attribution = ["# Attribution", ""]
    for s in SOURCES.values():  # required statement quoted verbatim, licence on its own line
        attribution += [f"## {s['publisher']}", "",
                        f"- Required attribution: \"{s['attribution'].format(year=year)}\"",
                        f"- Licence: {s['licence']} <{s['licence_url']}>", ""]
    (dest / "ATTRIBUTION.md").write_text("\n".join(attribution) + "\n", encoding="utf-8")
    (dest / "DATASET_HEALTH.md").write_text(health_markdown(dest), encoding="utf-8", newline="\n")
    # 2. raw snapshots: a separate archive with its own checksum
    raw_info = None
    if a.include_raw:
        info = pack_raw(manifest, Path(a.raw_dir) if a.raw_dir else paths.raw, raw_path)
        raw_info = {"file": raw_path.name, "sha256": checksum(raw_path), **info}
        (root / f"{raw_path.name}.sha256").write_text(f"{raw_info['sha256']}  {raw_path.name}\n", encoding="utf-8")
        print(f"raw snapshots: {raw_info}")
    write_platform_files(dest, a.version, meta_dir, raw_info)
    sums = [f"{checksum(p)}  {p.relative_to(dest).as_posix()}"
            for p in sorted(dest.rglob("*")) if p.is_file() and p.name != "SHA256SUMS"]
    (dest / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(dest)
    if a.archive:
        archive = root / f"{name}.tar.gz"
        pack_folder(dest, archive)  # byte-reproducible: same build and version give the same archive
        (root / f"{archive.name}.sha256").write_text(f"{checksum(archive)}  {archive.name}\n", encoding="utf-8")
        print(archive)
    return 0


RELEASE_DOCS = ("data_dictionary.md", "data_quality.md", "licensing.md")


def source_checkout() -> Path | None:
    """The repository whose docs/ and CITATION.cff go into a release: the package's own checkout
    (editable install), else the current directory. None if neither holds them."""
    for root in (REPO_ROOT, Path.cwd()):
        if (root / "CITATION.cff").is_file() and all((root / "docs" / d).is_file() for d in RELEASE_DOCS):
            return root
    return None


def release_name(manifest: dict, version: str) -> str:
    """``gb-grid-risk-data-<coverage>-v<version>``; coverage is the build year (or window)."""
    p = manifest.get("parameters", {})
    start, end = p.get("start"), p.get("end")
    if start and end:
        cov = start[:4] if start[:4] == end[:4] and start[5:] == "01-01" and end[5:] == "12-31" else f"{start}_{end}"
    else:
        cov = "all"
    return f"gb-grid-risk-data-{cov}-v{version}"


def cmd_health(a) -> int:
    text = health_markdown(a.folder)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8", newline="\n")
        print(a.out)
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gbgrid", description="GB balancing, renewable and constraint research data")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--log-file", default=os.environ.get("GBGRID_LOG_FILE"))
    p.add_argument("--log-level", default=os.environ.get("GBGRID_LOG_LEVEL", "INFO"))
    sp = p.add_subparsers(dest="command", required=True)

    sp.add_parser("paths", help="Show resolved data directories (from GBGRID_* variables)")
    sp.add_parser("datasets", help="List datasets, grains and information classes")
    sp.add_parser("schema", help="Print the column dictionary as Markdown")

    f = sp.add_parser("fetch", help="Archive raw snapshots for a date window (resumable)")
    f.add_argument("datasets", nargs="*", default=["all"], help=f"any of {list(DATASETS)} or 'all'")
    f.add_argument("--start", type=_date, required=True)
    f.add_argument("--end", type=_date, required=True)
    f.add_argument("--refresh", action="store_true", help="Fetch a new vintage even if one exists")
    f.add_argument("--max-partitions", type=int, help="Stop after this many new partitions (smoke tests)")
    f.add_argument("--raw-dir")

    b = sp.add_parser("build", help="Normalise, validate and write Parquet fact tables + manifest")
    b.add_argument("datasets", nargs="*", default=["all"])
    b.add_argument("--start", type=_date)
    b.add_argument("--end", type=_date)
    b.add_argument("--asof", help="Use only snapshots retrieved at/before this UTC time")
    b.add_argument("--raw-dir")
    b.add_argument("--out-dir")
    b.add_argument("--format", choices=("parquet", "csv"), default="parquet")
    b.add_argument("--allow-gaps", action="store_true", help="Downgrade missing settlement days to warnings")
    b.add_argument("--full-range", nargs="+", metavar="DATASET",
                   help="Build these datasets over every archived event date, ignoring --start/--end "
                        "(for rolling-window sources such as boundary_limits)")

    v = sp.add_parser("verify", help="Verify a manifest's checksums and row counts")
    v.add_argument("manifest")

    h = sp.add_parser("health", help="Write a static dataset health summary (Markdown) for a build or release")
    h.add_argument("folder")
    h.add_argument("--out")

    r = sp.add_parser("release", help="Package a validated build into an immutable release directory")
    r.add_argument("--version", required=True)
    r.add_argument("--processed")
    r.add_argument("--release-root")
    r.add_argument("--archive", action="store_true", help="Also write a .tar.gz")
    r.add_argument("--include-raw", action="store_true",
                   help="Add raw_snapshots.tar.gz with exactly the raw snapshots the build used")
    r.add_argument("--raw-dir")

    # v0.1-compatible aliases
    fp = sp.add_parser("fetch-prices", help="(v0.1) alias for: fetch system_prices")
    fp.add_argument("--start", type=_date, required=True)
    fp.add_argument("--end", type=_date, required=True)
    fp.add_argument("--raw-dir")
    fb = sp.add_parser("fetch-boundaries", help="(v0.1) alias for: fetch boundary_limits")
    fb.add_argument("--raw-dir")
    return p


def main(argv=None) -> int:
    parser = build_parser()
    a = parser.parse_args(argv)
    setup_logging(a.log_level, a.log_file)
    if a.command == "paths":
        print(json.dumps(Paths.from_env().as_dict(), indent=2))
        return 0
    if a.command == "datasets":
        for name, spec in TABLES.items():
            print(f"{name:16} {spec.source:28} {spec.grain}")
        return 0
    if a.command == "schema":
        from .schemas import markdown_tables
        print(markdown_tables())
        return 0
    if a.command == "fetch-prices":
        a.datasets, a.refresh, a.max_partitions = ["system_prices"], False, None
        return cmd_fetch(a)
    if a.command == "fetch-boundaries":
        today = datetime.now(timezone.utc).date()
        a.datasets, a.start, a.end, a.refresh, a.max_partitions = ["boundary_limits"], today, today, False, None
        return cmd_fetch(a)
    if a.command == "fetch":
        return cmd_fetch(a)
    if a.command == "build":
        return cmd_build(a, parser)
    if a.command == "verify":
        return cmd_verify(a)
    if a.command == "release":
        return cmd_release(a)
    if a.command == "health":
        return cmd_health(a)
    parser.error(f"unknown command {a.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())

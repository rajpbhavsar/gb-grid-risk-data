"""Dataset manifests: row counts, SHA-256 checksums, schemas, raw-input lineage,
code/environment versions and source licences. ``verify`` re-checks a manifest.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any

import pyarrow as pa

from . import __version__
from .io import checksum, utc_now, write_json
from .schemas import TABLES

MANIFEST_SCHEMA = "gbgrid.manifest/1"

SOURCES = {
    "elexon": {
        "publisher": "Elexon Limited (BMRS / Insights Solution)",
        "licence": "Elexon: Licence to use BMRS open data",
        "licence_url": "https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/",
        "attribution": "Contains BMRS data © Elexon Limited copyright and database right {year}.",
        "api": "https://data.elexon.co.uk/bmrs/api/v1",
    },
    "neso": {
        "publisher": "National Energy System Operator (NESO) Data Portal",
        "licence": "NESO Open Data Licence v1.0",
        "licence_url": "https://www.neso.energy/data-portal/neso-open-licence",
        "attribution": "Supported by National Energy SO Open Data",
        "api": "https://api.neso.energy/api/3/action",
    },
}


def git_commit() -> str | None:
    if os.environ.get("GBGRID_GIT_COMMIT"):
        return os.environ["GBGRID_GIT_COMMIT"]
    here = Path(__file__).resolve().parent
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, cwd=here)
        if out.returncode != 0 or not out.stdout.strip():
            return None
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                                capture_output=True, text=True, timeout=5, cwd=here)
        dirty = status.returncode == 0 and bool(status.stdout.strip())
        return out.stdout.strip() + ("-dirty" if dirty else "")
    except (OSError, subprocess.SubprocessError):
        return None


def schema_fingerprint(table_name: str) -> str:
    return hashlib.sha256(str(TABLES[table_name].arrow_schema()).encode()).hexdigest()[:16]


def content_fingerprint(files: list[dict]) -> str:
    """Hash over (path, sha256) pairs: equal for byte-identical rebuilds."""
    h = hashlib.sha256()
    for f in sorted(files, key=lambda x: x["path"]):
        h.update(f"{f['path']}\0{f['sha256']}\n".encode())
    return h.hexdigest()


def build_manifest(files: list[dict], inputs: dict[str, list[dict]], validation: list[dict],
                   parameters: dict[str, Any]) -> dict[str, Any]:
    tables = sorted({f["table"] for f in files})
    sources = sorted({TABLES[t].source.split(":")[0] for t in tables})
    return {
        "schema": MANIFEST_SCHEMA,
        "dataset": "gb-grid-risk-data",
        "built_at_utc": utc_now(),
        "content_fingerprint": content_fingerprint(files),
        "code": {"gbgrid_version": __version__, "git_commit": git_commit(),
                 "python": platform.python_version(), "pyarrow": pa.__version__},
        "parameters": parameters,
        "tables": {t: {"rows": sum(f["rows"] for f in files if f["table"] == t),
                       "schema_fingerprint": schema_fingerprint(t),
                       "primary_key": list(TABLES[t].primary_key),
                       "grain": TABLES[t].grain} for t in tables},
        "files": files,
        "inputs": {t: inputs.get(t, []) for t in tables},
        "validation": [{"table": v["table"], "status": v["status"], "rows": v["rows"]} for v in validation],
        "sources": {s: SOURCES[s] for s in sources},
    }


def verify(manifest_path: str | Path) -> list[str]:
    """Return a list of problems (empty if every file matches its checksum and row count)."""
    import pyarrow.parquet as pq

    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    base = manifest_path.parent
    problems = []
    for f in manifest["files"]:
        path = base / f["path"]
        if not path.is_file():
            problems.append(f"missing: {f['path']}")
            continue
        if checksum(path) != f["sha256"]:
            problems.append(f"sha256 mismatch: {f['path']}")
            continue
        if path.suffix == ".parquet" and pq.ParquetFile(path).metadata.num_rows != f["rows"]:
            problems.append(f"row count mismatch: {f['path']}")
    if content_fingerprint(manifest["files"]) != manifest["content_fingerprint"]:
        problems.append("content_fingerprint does not match file list")
    return problems


def write_manifest(out_dir: Path, manifest: dict) -> Path:
    return write_json(Path(out_dir) / "manifest.json", manifest)

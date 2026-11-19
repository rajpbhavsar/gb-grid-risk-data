"""Read released or locally built tables, and fetch a release archive with checksum verification.

>>> from gbgrid.data import read
>>> prices = read("system_prices", "gb-grid-risk-data-2025-v0.2.0")            # a release folder
>>> jan = read("system_prices", "gb-grid-risk-data-2025-v0.2.0", start="2025-01-01", end="2025-01-31")

A release folder and a build folder have the same layout: ``<table>/<table>_<year>.parquet``.
Without a folder argument, ``GBGRID_PROCESSED_DIR`` (or ``$GBGRID_DATA_ROOT/processed``) is used.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import tempfile
import urllib.request
from datetime import date
from pathlib import Path, PurePosixPath

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .config import Paths
from .schemas import TABLES


def _base(data_dir: str | Path | None) -> Path:
    return Path(data_dir) if data_dir else Paths.from_env().processed


def available(data_dir: str | Path | None = None) -> dict[str, list[int]]:
    """Tables present in a release or build folder, with the years of their files."""
    base = _base(data_dir)
    out = {}
    for name in TABLES:
        years = sorted(int(f.stem.rsplit("_", 1)[1]) for f in (base / name).glob(f"{name}_*.parquet"))
        if years:
            out[name] = years
    return out


def read(table: str, data_dir: str | Path | None = None, columns: list[str] | None = None,
         start: str | date | None = None, end: str | date | None = None,
         years: list[int] | None = None) -> pd.DataFrame:
    """Load one table as a DataFrame.

    ``start``/``end`` are inclusive dates applied to the table's event-date column
    (``settlement_date``, ``date``, ``data_date``, or the UTC date of ``start_time_utc`` for
    hourly wind forecasts). ``years`` limits which yearly files are opened.
    """
    if table not in TABLES:
        raise ValueError(f"Unknown table {table!r}; choose from {list(TABLES)}")
    spec = TABLES[table]
    base = _base(data_dir)
    files = sorted((base / table).glob(f"{table}_*.parquet"))
    if years is not None:
        files = [f for f in files if int(f.stem.rsplit("_", 1)[1]) in set(years)]
    lo = date.fromisoformat(str(start)) if start else None
    hi = date.fromisoformat(str(end)) if end else None
    if lo and hi and lo > hi:
        raise ValueError("start is after end")
    if lo or hi:  # skip yearly files outside the requested range
        files = [f for f in files
                 if (lo is None or int(f.stem.rsplit("_", 1)[1]) >= lo.year)
                 and (hi is None or int(f.stem.rsplit("_", 1)[1]) <= hi.year)]
    if not files:
        raise FileNotFoundError(f"No Parquet files for {table} under {base / table} matching the request")
    need = None if columns is None else list(dict.fromkeys([*columns, spec.event_date_column]))
    tables = []
    for f in files:
        t = pq.read_table(f, columns=need)
        if lo or hi:
            d = t.column(spec.event_date_column)
            if pa.types.is_timestamp(d.type):
                d = pc.cast(d, pa.date32())  # UTC date of a UTC timestamp
            mask = None
            if lo:
                mask = pc.greater_equal(d, pa.scalar(lo, pa.date32()))
            if hi:
                m2 = pc.less_equal(d, pa.scalar(hi, pa.date32()))
                mask = m2 if mask is None else pc.and_(mask, m2)
            t = t.filter(mask)
        tables.append(t)
    df = pa.concat_tables(tables).to_pandas()
    if columns is not None:
        df = df[columns]
    return df.reset_index(drop=True)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_release(folder: str | Path) -> list[str]:
    """Check every file listed in a release folder's ``SHA256SUMS``. Returns problems (empty = intact)."""
    folder = Path(folder)
    sums = folder / "SHA256SUMS"
    if not sums.is_file():
        return [f"{sums} is missing"]
    problems = []
    for line in sums.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split("  ", 1)
        path = folder / name
        if not path.is_file():
            problems.append(f"missing: {name}")
        elif _sha256(path) != digest:
            problems.append(f"checksum mismatch: {name}")
    return problems


def _safe_member(m: tarfile.TarInfo) -> PurePosixPath:
    """Accept only plain relative paths to regular files or directories."""
    name = m.name
    p = PurePosixPath(name)
    if (not name or "\\" in name or p.is_absolute() or ".." in p.parts
            or (len(name) > 1 and name[1] == ":")):  # drive letters such as C:
        raise ValueError(f"Unsafe path in archive: {name!r}")
    if not (m.isfile() or m.isdir()):  # links, devices, FIFOs and other special members
        raise ValueError(f"Unsupported member type in archive: {name!r}")
    return p


def _extract(archive: Path, dest: Path) -> None:
    """Portable, conservative extraction (same behaviour on every supported Python version)."""
    root = dest.resolve()
    with tarfile.open(archive, "r:gz") as tar:
        members = [(m, _safe_member(m)) for m in tar.getmembers()]
        for m, rel in members:
            out = (root / Path(*rel.parts)).resolve()
            if out != root and root not in out.parents:
                raise ValueError(f"Archive member escapes the destination: {m.name!r}")
            if m.isdir():
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            with src, open(out, "wb") as fh:
                shutil.copyfileobj(src, fh)


def fetch(url: str, sha256: str, cache_dir: str | Path | None = None, verify: bool = True,
          repair: bool = True) -> Path:
    """Download (or copy) a release ``.tar.gz``, verify its SHA-256, extract it, return the folder.

    ``url`` may be ``https://...``, ``file://...`` or a local path. Nothing is extracted unless the
    archive checksum matches. Extraction is cached under ``cache_dir`` (default ``$GBGRID_CACHE`` or
    ``~/.cache/gbgrid``) in a folder named after the checksum.

    On a cache hit, ``verify=True`` re-checks every file against the release's own ``SHA256SUMS``
    (a few seconds for a 5 MB release). If the cache is damaged, ``repair=True`` downloads and
    extracts it again; ``repair=False`` raises instead.
    """
    sha256 = sha256.lower().strip()
    cache = Path(cache_dir or os.environ.get("GBGRID_CACHE") or Path.home() / ".cache" / "gbgrid")
    target = cache / sha256[:16]
    marker = target / ".archive_sha256"
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == sha256:
        try:
            root = _release_root(target)
            problems = verify_release(root) if verify else []
        except FileNotFoundError as exc:
            problems = [str(exc)]
        if not problems:
            return root
        if not repair:
            raise ValueError(f"Cached release {target} failed verification: {problems[:5]}")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        archive = Path(tmp) / "release.tar.gz"
        if "://" in url and not url.startswith("file://"):
            with urllib.request.urlopen(url, timeout=120) as resp, open(archive, "wb") as out:  # noqa: S310
                shutil.copyfileobj(resp, out)
        else:
            src = Path(urllib.request.url2pathname(url[7:])) if url.startswith("file://") else Path(url)
            shutil.copyfile(src, archive)
        got = _sha256(archive)
        if got != sha256:
            raise ValueError(f"SHA-256 mismatch for {url}: expected {sha256}, got {got}")
        staging = Path(tmp) / "x"
        staging.mkdir()
        _extract(archive, staging)
        problems = verify_release(_release_root(staging))
        if problems:
            raise ValueError(f"Release contents do not match their SHA256SUMS: {problems[:5]}")
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(staging), target)
        marker.write_text(sha256 + "\n", encoding="utf-8")
    return _release_root(target)


def _release_root(folder: Path) -> Path:
    """The extracted folder that contains ``manifest.json`` (archives hold one top-level folder)."""
    if (folder / "manifest.json").is_file():
        return folder
    found = [p.parent for p in folder.glob("*/manifest.json")]
    if len(found) != 1:
        raise FileNotFoundError(f"Expected one release folder with manifest.json under {folder}")
    return found[0]

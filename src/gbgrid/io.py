"""UTC helpers, immutable raw-snapshot archive, checksums and table writers.

Raw snapshot layout (one directory per retrieval, never overwritten)::

    <raw>/<source>/<dataset>/<partition_key>=<value>/retrieved=<snapshot_id>/
        meta.json            request URLs, retrieval time, HTTP headers, SHA-256
        page-0000.json.gz    exact response body bytes (gzip, mtime=0)

Snapshots are written to a hidden temporary directory and renamed into place,
so an interrupted job never leaves a partial snapshot that looks complete.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import __version__
from .http import HttpResult

SNAPSHOT_SCHEMA = "gbgrid.raw_snapshot/1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def snapshot_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def write_json(path, payload) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                   encoding="utf-8")
    os.replace(tmp, path)
    return path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checksum(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for part in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


# --------------------------------------------------------------------------- snapshots
@dataclass(frozen=True)
class Snapshot:
    path: Path
    meta: dict[str, Any]
    pages: list[Any]

    @property
    def retrieved_at_utc(self) -> str:
        return self.meta["retrieved_at_utc"]


def partition_dir(raw_dir, source: str, dataset: str, key: str, value: str) -> Path:
    return Path(raw_dir) / source / dataset / f"{key}={value}"


def write_snapshot(raw_dir, source: str, dataset: str, partition: tuple[str, str],
                   pages: Sequence[HttpResult], extra: dict[str, Any] | None = None) -> Path:
    key, value = partition
    parent = partition_dir(raw_dir, source, dataset, key, value)
    parent.mkdir(parents=True, exist_ok=True)
    sid = snapshot_id()
    final = parent / f"retrieved={sid}"
    tmp = parent / f".tmp-retrieved={sid}"
    tmp.mkdir()
    try:
        page_meta = []
        for i, page in enumerate(pages):
            name = f"page-{i:04d}.json.gz"
            (tmp / name).write_bytes(gzip.compress(page.body, compresslevel=9, mtime=0))
            page_meta.append({"file": name, "url": page.url, "http_status": page.status,
                              "bytes": len(page.body), "sha256": sha256_bytes(page.body),
                              "headers": page.headers})
        meta = {"schema": SNAPSHOT_SCHEMA, "source": source, "dataset": dataset,
                "partition": {key: value}, "snapshot_id": sid,
                "retrieved_at_utc": datetime.strptime(sid, "%Y%m%dT%H%M%S%fZ")
                .replace(tzinfo=timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
                "gbgrid_version": __version__, "pages": page_meta, **(extra or {})}
        write_json(tmp / "meta.json", meta)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return final


def list_snapshots(partition: Path) -> list[Path]:
    """Completed snapshots of one partition, oldest first."""
    if not partition.is_dir():
        return []
    return sorted(p for p in partition.iterdir()
                  if p.is_dir() and p.name.startswith("retrieved=") and (p / "meta.json").is_file())


def select_snapshot(partition: Path, asof: str | None = None) -> Path | None:
    """Latest snapshot, optionally the latest retrieved at or before ``asof`` (UTC ISO)."""
    chosen = None
    for snap in list_snapshots(partition):
        if asof is not None:
            retrieved = json.loads((snap / "meta.json").read_text(encoding="utf-8"))["retrieved_at_utc"]
            if _parse_utc(retrieved) > _parse_utc(asof):
                continue
        chosen = snap
    return chosen


def read_snapshot(path: Path, verify: bool = True) -> Snapshot:
    meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    pages = []
    for page in meta["pages"]:
        body = gzip.decompress((path / page["file"]).read_bytes())
        if verify and sha256_bytes(body) != page["sha256"]:
            raise ValueError(f"Checksum mismatch in raw snapshot {path / page['file']}")
        pages.append(json.loads(body))
    return Snapshot(path=path, meta=meta, pages=pages)


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"Naive timestamp is not accepted: {value}")
    return parsed.astimezone(timezone.utc)


# --------------------------------------------------------------------------- tables
def write_parquet(table, path) -> Path:
    """Deterministic Parquet: fixed compression, no pandas metadata, atomic rename."""
    import pyarrow.parquet as pq

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    pq.write_table(table, tmp, compression="zstd", compression_level=9,
                   use_dictionary=True, write_statistics=True, row_group_size=1_000_000)
    os.replace(tmp, path)
    return path


def write_csv(rows: Iterable[dict], path, columns: Sequence[str]) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path

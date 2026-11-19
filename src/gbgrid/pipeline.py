"""Dataset registry, resumable chunked fetching and deterministic builds.

* **Fetch** works one partition (settlement date, UTC publish day, financial
  year, or whole resource) at a time. A partition that already has a completed
  raw snapshot is skipped unless ``refresh=True``, so a killed job can simply be
  resubmitted. ``refresh=True`` adds a *new* vintage; old snapshots are kept.
* **Build** reads the latest snapshot per partition (or the latest retrieved at
  or before ``asof``), normalises, types and sorts the rows and writes one
  Parquet file per table and event year. Identical raw inputs give identical
  output bytes for a given pyarrow version.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import pyarrow as pa
import pyarrow.compute as pc

from . import schemas as S
from . import transform as T
from .config import Paths
from .http import HttpClient, HttpResult
from .io import (checksum, list_snapshots, read_snapshot, select_snapshot, snapshot_id,
                 write_csv, write_json, write_parquet, write_snapshot)
from .logs import event
from .settlement import date_range
from .sources import elexon, neso

log = logging.getLogger(__name__)


class EmptyPartition(ValueError):
    pass


@dataclass(frozen=True)
class FetchOutput:
    pages: list[HttpResult]
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Dataset:
    spec: S.TableSpec
    source: str
    partition_key: str
    partitions: Callable[[HttpClient, date, date, date], list[str]]
    fetch: Callable[[HttpClient, str], FetchOutput]
    records: Callable[[list], list[dict]]
    normalise: Callable[[list[dict], T.Context], list[dict]]
    vintage_status: str
    min_records: int = 1

    @property
    def name(self) -> str:
        return self.spec.name


# --------------------------------------------------------------------------- partition plans
def _settlement_days(lag_days: int = 1):
    def plan(_client, start, end, today):
        last = min(end, today - timedelta(days=lag_days)) if today else end
        return [d.isoformat() for d in date_range(start, last)] if last >= start else []
    return plan


def _publish_days(lookback_days: int):
    def plan(_client, start, end, today):
        last = min(end, today - timedelta(days=1)) if today else end
        first = start - timedelta(days=lookback_days)
        return [d.isoformat() for d in date_range(first, last)] if last >= first else []
    return plan


def _whole_resource(_client, _start, _end, _today):
    return ["full_resource"]


def financial_year(d: date) -> str:
    return f"{d.year}-{d.year + 1}" if d.month >= 4 else f"{d.year - 1}-{d.year}"


def _financial_years(_client, start, end, today):
    last = min(end, today) if today else end
    return sorted({financial_year(d) for d in date_range(start, last)}) if last >= start else []


# --------------------------------------------------------------------------- fetchers
def _elexon(url_for: Callable[[str], str], source_dataset: str):
    def fetch(client: HttpClient, value: str) -> FetchOutput:
        return FetchOutput(elexon.fetch_one(client, url_for(value)), {"source_dataset": source_dataset})
    return fetch


def _fetch_boundaries(client: HttpClient, _value: str) -> FetchOutput:
    pages = neso.datastore_pages(client, neso.RESOURCE_ID, limit=1000, max_records=20000)
    return FetchOutput(pages, {"source_dataset": f"neso:{neso.RESOURCE_ID}", "source_page": neso.SOURCE_PAGE})


def _fetch_constraints(client: HttpClient, fy: str) -> FetchOutput:
    ids = constraint_ids(client)
    if fy not in ids:
        raise EmptyPartition(f"No NESO constraint-breakdown resource for financial year {fy}")
    pages = neso.datastore_pages(client, ids[fy], limit=1000, max_records=1000)
    return FetchOutput(pages, {"source_dataset": f"neso:{ids[fy]}", "source_page": neso.CONSTRAINT_PAGE})


_CONSTRAINT_IDS: dict[int, dict[str, str]] = {}


def constraint_ids(client: HttpClient) -> dict[str, str]:
    key = id(client)  # one package_show lookup per client (i.e. per run)
    if key not in _CONSTRAINT_IDS:
        _CONSTRAINT_IDS[key] = neso.constraint_resource_ids(client)
    return _CONSTRAINT_IDS[key]


DATASETS: dict[str, Dataset] = {d.name: d for d in (
    Dataset(S.SYSTEM_PRICES, "elexon", "settlement_date", _settlement_days(1),
            _elexon(elexon.system_prices_url, "elexon:DISEBSP"), T.elexon_records,
            T.normalise_system_prices, "latest_settlement_run_at_retrieval"),
    Dataset(S.BOUNDARY_LIMITS, "neso", "scope", _whole_resource, _fetch_boundaries,
            T.ckan_records, T.normalise_boundary, "latest_accessible_snapshot"),
    Dataset(S.CONSTRAINT_COSTS, "neso", "financial_year", _financial_years, _fetch_constraints,
            T.ckan_records, T.normalise_constraint_costs, "latest_accessible_snapshot_refreshed_weekly"),
    Dataset(S.WIND_FORECAST, "elexon", "publish_date", _publish_days(3),
            _elexon(lambda d: elexon.publish_window_url("WINDFOR", d), "elexon:WINDFOR"),
            T.elexon_records, T.normalise_wind_forecast, "immutable_published_vintages"),
    Dataset(S.WIND_OUTTURN, "elexon", "settlement_date", _settlement_days(1),
            _elexon(elexon.fuelhh_wind_url, "elexon:FUELHH"), T.elexon_records,
            T.normalise_wind_outturn, "published_outturn"),
    Dataset(S.DEMAND_FORECAST, "elexon", "publish_date", _publish_days(2),
            _elexon(lambda d: elexon.publish_window_url("NDF", d), "elexon:NDF"),
            T.elexon_records, T.normalise_demand_forecast, "immutable_published_vintages"),
    Dataset(S.DEMAND_OUTTURN, "elexon", "settlement_date", _settlement_days(1),
            _elexon(elexon.demand_outturn_url, "elexon:INDO/ITSDO"), T.elexon_records,
            T.normalise_demand_outturn, "published_initial_outturn"),
)}


def resolve(names: list[str] | None) -> list[str]:
    if not names or names == ["all"]:
        return list(DATASETS)
    unknown = [n for n in names if n not in DATASETS]
    if unknown:
        raise ValueError(f"Unknown dataset(s) {unknown}; choose from {list(DATASETS)}")
    return names


# --------------------------------------------------------------------------- fetch
def fetch_dataset(name: str, start: date, end: date, paths: Paths, client: HttpClient | None = None,
                  refresh: bool = False, clamp_to_today: bool = True,
                  max_partitions: int | None = None) -> dict:
    ds = DATASETS[name]
    client = client or HttpClient()
    today = datetime.now(timezone.utc).date() if clamp_to_today else None
    values = ds.partitions(client, start, end, today)
    report = {"dataset": name, "window": [start.isoformat(), end.isoformat()], "refresh": refresh,
              "started_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "planned": len(values), "written": [], "skipped": [], "failed": []}
    attempted = 0
    for value in values:
        pdir = paths.raw / ds.source / name / f"{ds.partition_key}={value}"
        if list_snapshots(pdir) and not refresh:
            report["skipped"].append(value)
            continue
        if max_partitions is not None and attempted >= max_partitions:
            break
        attempted += 1
        try:
            out = ds.fetch(client, value)
            n = len(ds.records([p.json() for p in out.pages]))
            if n < ds.min_records:
                raise EmptyPartition(f"{name} {ds.partition_key}={value}: source returned no records")
            path = write_snapshot(paths.raw, ds.source, name, (ds.partition_key, value), out.pages,
                                  extra={**out.extra, "record_count": n, "vintage_status": ds.vintage_status})
            report["written"].append(str(path))
            event(log, "snapshot written", dataset=name, partition=value, records=n)
        except Exception as exc:  # recorded, reported and surfaced via exit status
            report["failed"].append({"partition": value, "error": f"{type(exc).__name__}: {exc}"})
            event(log, "partition failed", logging.ERROR, dataset=name, partition=value, error=repr(exc))
    report["finished_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report["http_requests"] = client.request_count
    write_json(paths.raw / ds.source / name / "_fetch_reports" / f"{snapshot_id()}.json", report)
    return report


# --------------------------------------------------------------------------- build
def _event_dates(table: pa.Table, spec: S.TableSpec) -> pa.Array:
    col = table.column(spec.event_date_column)
    return pc.cast(col, pa.date32()) if pa.types.is_timestamp(col.type) else col


def drop_exact_duplicates(table: pa.Table) -> tuple[pa.Table, int]:
    """Remove rows identical in *every* column (a known Elexon NDF quirk). Rows that
    share a primary key but differ in value are kept, so validation still fails on them."""
    if table.num_rows == 0:
        return table, 0
    unique = table.group_by(table.column_names, use_threads=False).aggregate([]).select(table.column_names)
    return unique.cast(table.schema), table.num_rows - unique.num_rows


def load_table(name: str, raw_dir: Path, start: date | None = None, end: date | None = None,
               asof: str | None = None) -> tuple[pa.Table, list[dict], dict]:
    """Normalise the selected snapshot of every partition into one typed table.

    Returns ``(table, inputs, notes)`` where ``notes`` records deterministic
    clean-up applied (currently: exact duplicate source records removed)."""
    ds = DATASETS[name]
    base = Path(raw_dir) / ds.source / name
    tables, inputs = [], []
    for pdir in sorted(base.glob(f"{ds.partition_key}=*")):
        snap = select_snapshot(pdir, asof)
        if snap is None:
            continue
        s = read_snapshot(snap)
        rel = snap.relative_to(raw_dir).as_posix()
        ctx = T.Context(s.meta["retrieved_at_utc"], s.meta.get("source_dataset", ds.spec.source),
                        rel, s.meta.get("partition", {}))
        tables.append(T.to_arrow(ds.normalise(ds.records(s.pages), ctx), ds.spec))
        inputs.append({"snapshot": rel, "retrieved_at_utc": s.meta["retrieved_at_utc"],
                       "meta_sha256": checksum(snap / "meta.json")})
    schema = ds.spec.arrow_schema()
    table = pa.concat_tables(tables) if tables else schema.empty_table()
    if start or end:
        dates = _event_dates(table, ds.spec)
        mask = pc.and_(pc.greater_equal(dates, pa.scalar(start or date.min, pa.date32())),
                       pc.less_equal(dates, pa.scalar(end or date.max, pa.date32())))
        table = table.filter(mask)
    table, removed = drop_exact_duplicates(table)
    # Full-row sort: primary key first, then every column, so output order (and bytes)
    # never depends on hash-aggregation order.
    order = list(ds.spec.primary_key) + [c for c in table.column_names if c not in ds.spec.primary_key]
    table = table.sort_by([(k, "ascending") for k in order])
    return table, inputs, {"exact_duplicate_source_records_removed": removed}


def write_table_files(table: pa.Table, spec: S.TableSpec, out_dir: Path, fmt: str = "parquet") -> list[dict]:
    """One file per event year: <out>/<table>/<table>_<year>.<ext>."""
    if fmt not in ("parquet", "csv"):
        raise ValueError("fmt must be parquet or csv")
    files = []
    years = pc.year(_event_dates(table, spec)) if table.num_rows else pa.array([], pa.int64())
    for year in sorted(set(years.to_pylist())):
        part = table.filter(pc.equal(years, year))
        path = Path(out_dir) / spec.name / f"{spec.name}_{year}.{fmt}"
        if fmt == "parquet":
            write_parquet(part, path)
        else:
            write_csv(part.to_pylist(), path, spec.column_names)
        files.append({"table": spec.name, "year": year, "path": path.relative_to(out_dir).as_posix(),
                      "rows": part.num_rows, "bytes": path.stat().st_size, "sha256": checksum(path)})
    return files

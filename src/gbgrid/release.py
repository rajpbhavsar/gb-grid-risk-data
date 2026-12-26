"""Release-package helpers: dataset card, platform metadata drafts and a raw-snapshot archive.

Nothing here publishes anything. Account identifiers (Kaggle username, repository URL, DOI)
are left as explicit placeholders that the maintainer fills in at publication time.
"""
from __future__ import annotations

import gzip
import io
import json
import tarfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq

from .manifest import SOURCES
from .schemas import TABLES

TITLE = "GB Grid Risk Data"
KEYWORDS = ["electricity", "great-britain", "imbalance-price", "wind-forecast", "transmission-constraints",
            "energy", "time-series", "point-in-time"]
AUTHOR_NAME = "Raj Bhavsar"
AUTHOR_CITATION = "Bhavsar, Raj"  # Zenodo creator format: Family, Given
AFFILIATION = "Imperial College London, Department of Chemical Engineering"


def _year() -> int:
    return datetime.now(timezone.utc).year


def _bounds(values) -> tuple[Any, Any]:
    lo, hi = pc.min(values).as_py(), pc.max(values).as_py()
    return lo, hi


def table_coverage(release_dir: Path, manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Rows, event-date range, publication range (vintaged tables) and retrieval range per table,
    read from the packaged Parquet files."""
    cov: dict[str, dict[str, Any]] = {}
    for f in manifest["files"]:
        t = f["table"]
        spec = TABLES[t]
        cols = [spec.event_date_column, "retrieved_at_utc"]
        pub = next((c for c in ("published_at_utc", "publication_date") if c in spec.column_names), None)
        if pub:
            cols.append(pub)
        tab = pq.read_table(release_dir / f["path"], columns=cols)
        found = {"event": _bounds(tab.column(spec.event_date_column)),
                 "retrieved": _bounds(tab.column("retrieved_at_utc"))}
        if pub:
            found["published"] = _bounds(tab.column(pub))
        c = cov.setdefault(t, {"rows": 0, "files": []})
        c["rows"] += f["rows"]
        c["files"].append(f["path"])
        for k, (lo, hi) in found.items():
            if k in c:
                lo, hi = min(c[k][0], lo), max(c[k][1], hi)
            c[k] = (lo, hi)
    return cov


def _day(x: Any) -> str:
    return str(x.date() if hasattr(x, "hour") else x)


def licence_text() -> str:
    lines = ["Code: MIT. Data: redistributed under each source's own licence (not relicensed):"]
    for s in SOURCES.values():
        lines.append(f"- {s['publisher']}: {s['licence']} ({s['licence_url']}). "
                     f"Attribution: \"{s['attribution'].format(year=_year())}\"")
    return "\n".join(lines)


def dataset_card(release_dir: Path, manifest: dict[str, Any], version: str,
                 raw_info: dict[str, Any] | None = None) -> str:
    cov = table_coverage(release_dir, manifest)
    params = manifest.get("parameters", {})
    snapshot = set(params.get("full_range") or [])

    def row(t: str, c: dict[str, Any]) -> str:
        e, r = c["event"], c["retrieved"]
        p = f"{_day(c['published'][0])} to {_day(c['published'][1])}" if "published" in c else "-"
        return (f"| `{t}` | {TABLES[t].source} | {TABLES[t].grain} | {c['rows']:,} | "
                f"{_day(e[0])} to {_day(e[1])} | {p} | {_day(r[0])} to {_day(r[1])} |")

    head = ("| Table | Source | Grain | Rows | Event dates (first to last) | Published | Retrieved |\n"
            "|---|---|---|---|---|---|---|")
    hist = "\n".join(row(t, c) for t, c in sorted(cov.items()) if t not in snapshot)
    snap = "\n".join(row(t, c) for t, c in sorted(cov.items()) if t in snapshot)
    snap_block = "" if not snap else f"""
### Rolling-source snapshot (not historical coverage of the build window)

These tables come from sources that publish a rolling window only. They are built over every
archived date, regardless of the window above. Their event dates are NOT historical coverage of
{params.get('start')} to {params.get('end')}. Rows dated after retrieval are values the source
published for future periods (kept with the source's own labels), not observations. Earlier
history is unavailable from the source.

{head}
{snap}
"""
    raw = raw_info or {}
    raw_line = (f"The exact source responses used by this build are archived separately as "
                f"`{raw['file']}` (SHA-256 `{raw['sha256']}`, {raw['snapshots']:,} snapshots), under the same "
                f"source licences. The release page says whether that file is public." if raw else "Raw source snapshots are not included in this release.")
    return f"""# {TITLE}, release {version}

Half-hourly GB imbalance prices, wind and demand outturns, wind and demand forecast vintages with
their publish times, and NESO constraint costs and boundary limits. Each table keeps its native time grain and
records what is known about when each value became available.

Author and maintainer: {AUTHOR_NAME} ({AFFILIATION}).

## Load

```python
import pandas as pd
prices = pd.read_parquet("system_prices")          # one row per settlement period, UTC timestamps
ndf = pd.read_parquet("demand_forecast")           # all retrieved vintages, with published_at_utc and available_at_utc
```

The `gb-grid-risk-data` Python package adds date filters and point-in-time joins
(`gbgrid.data.read`, `gbgrid.asof.asof_features`). Column definitions: `docs/data_dictionary.md`.
Coverage, gaps and validation results: `DATASET_HEALTH.md`.

## Coverage

### Historical tables (event dates {params.get('start')} to {params.get('end')})

{head}
{hist}
{snap_block}
## Information availability

Every row has `information_class`, `available_at_utc` and `available_at_basis`. Forecast tables keep every
vintage with its source publish time, so a model can be given only what had been published before a decision
time. Values are as retrieved; a source may have revised a vintage after publishing it.
Settlement prices and constraint costs are the versions the sources returned at retrieval. The settlement run
behind each price is not identified, and neither table has a first-publication time;
treat them as outcomes. Wind forecasts (WINDFOR) and metered wind (FUELHH) are not treated as comparable, so
their difference cannot be read as forecast error. Details and source anomalies: `docs/data_quality.md`.

## Verify

```bash
sha256sum -c SHA256SUMS
```

Build fingerprint `{manifest.get('content_fingerprint')}`, built {manifest.get('built_at_utc')} from source revision
`{manifest.get('code', {}).get('git_commit')}`. `manifest.json` lists every input snapshot and output checksum.

{raw_line}

## Licence and attribution

{licence_text()}

See `ATTRIBUTION.md` and `docs/licensing.md`.

## Cite

{AUTHOR_CITATION} ({manifest.get('built_at_utc', '')[:4]}). {TITLE}, release {version}. Machine-readable citation: `CITATION.cff`.

## Report a problem

Open an issue in the GB Grid Risk Data source repository (linked from the page you downloaded this
release from) using the "Data problem" template. Give the release version, the build fingerprint above,
the table and the settlement date and period, and the source evidence for the expected value.
"""


def kaggle_metadata(card: str, version: str) -> dict[str, Any]:
    return {
        "title": f"{TITLE} (GB electricity)"[:50],
        "subtitle": "Imbalance prices, wind/demand forecast vintages, constraint costs"[:80],
        "id": "<kaggle-username>/gb-grid-risk-data",
        "isPrivate": True,  # flip only after explicit approval to publish
        "licenses": [{"name": "other"}],  # licence terms are stated in the description
        "keywords": KEYWORDS,
        "description": card,
        "version_notes": f"v{version}",
    }


def zenodo_metadata(card: str, version: str) -> dict[str, Any]:
    return {"metadata": {
        "title": f"{TITLE} v{version}",
        "upload_type": "dataset",
        "version": version,
        "description": card.replace("\n", "<br>"),
        "creators": [{"name": AUTHOR_CITATION, "affiliation": AFFILIATION}],
        "access_right": "open",
        "license": "other-at",  # "Other (Attribution)": data keeps the source licences
        "keywords": KEYWORDS,
        "notes": licence_text(),
        "related_identifiers": [{"relation": "isSupplementedBy", "identifier": "<repository URL>",
                                 "resource_type": "software"}],
    }}


def deterministic_targz(entries: list[tuple[str, Path]], out_path: Path) -> None:
    """Write ``(archive name, source file)`` pairs as a byte-reproducible tar.gz:
    sorted names, regular files only, mtime 0, uid/gid 0, mode 0644, gzip header without time or name."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, src in sorted(entries):
            data = src.read_bytes()
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as fh, gzip.GzipFile(fileobj=fh, mode="wb", mtime=0, filename="") as gz:
        gz.write(buf.getvalue())


def pack_folder(folder: Path, out_path: Path) -> None:
    """Deterministic tar.gz of a release folder, rooted at the folder's name."""
    files = [p for p in folder.rglob("*") if p.is_file()]
    deterministic_targz([(f"{folder.name}/{p.relative_to(folder).as_posix()}", p) for p in files], out_path)


def pack_raw(manifest: dict[str, Any], raw_dir: Path, out_path: Path) -> dict[str, Any]:
    """Deterministic tar.gz of exactly the raw snapshots the build used."""
    snaps = sorted({i["snapshot"] for inputs in manifest["inputs"].values() for i in inputs})
    entries = [(f"raw/{rel}/{p.name}", p) for rel in snaps for p in (raw_dir / rel).iterdir()]
    deterministic_targz(entries, out_path)
    return {"snapshots": len(snaps), "bytes": out_path.stat().st_size}


def write_platform_files(release_dir: Path, version: str, meta: Path | None = None,
                         raw_info: dict[str, Any] | None = None) -> None:
    """Dataset card inside the data folder; platform metadata drafts in ``meta`` (outside the archive)."""
    manifest = json.loads((release_dir / "manifest.json").read_text(encoding="utf-8"))
    card = dataset_card(release_dir, manifest, version, raw_info)
    (release_dir / "README.md").write_text(card, encoding="utf-8", newline="\n")
    meta = meta or release_dir.parent / f"{release_dir.name}-publication"
    meta.mkdir(parents=True, exist_ok=True)
    (meta / "kaggle_dataset-metadata.json").write_text(
        json.dumps(kaggle_metadata(card, version), indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    (meta / "zenodo.json").write_text(
        json.dumps(zenodo_metadata(card, version), indent=2, default=str) + "\n", encoding="utf-8", newline="\n")

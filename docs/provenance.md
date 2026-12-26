# Provenance

## Raw archive

```text
$GBGRID_RAW_DIR/<source>/<dataset>/<partition_key>=<value>/retrieved=<UTC snapshot id>/
    meta.json            request URL(s), HTTP status, kept headers (Date, ETag, Last-Modified),
                         retrieval time, SHA-256 and size of each uncompressed body,
                         record count, source dataset/resource id, gbgrid version
    page-0000.json.gz    exact response body (gzip, mtime=0 for deterministic bytes)
$GBGRID_RAW_DIR/<source>/<dataset>/_fetch_reports/<id>.json   what was planned / written / skipped / failed
```

| Dataset | Partition | Request unit |
|---|---|---|
| `system_prices`, `wind_outturn`, `demand_outturn` | `settlement_date=YYYY-MM-DD` | one settlement date |
| `wind_forecast`, `demand_forecast` | `publish_date=YYYY-MM-DD` | all vintages the source returns for that UTC day |
| `constraint_costs` | `financial_year=YYYY-YYYY` | one NESO financial-year resource |
| `boundary_limits` | `scope=full_resource` | the whole rolling resource |

- Snapshots are **never overwritten**. Each is written to a hidden `.tmp-*` directory and renamed into place, so an interrupted job never leaves a half-written snapshot that looks complete. Leftover `.tmp-*` directories are ignored and safe to delete.
- `read_snapshot` re-checks every page's SHA-256 before it is used.
- `fetch --refresh` adds a new vintage for a partition. This is how revisions of latest-revision sources (system prices, constraint costs, boundary limits) are captured over time.

## Processed outputs

Every row carries `source_dataset`, `source_snapshot` (path relative to the raw root) and `retrieved_at_utc`. `manifest.json` records:

- each output file's path, rows, bytes and SHA-256, plus a `content_fingerprint` over all of them;
- the schema fingerprint, primary key and grain of each table;
- every raw snapshot used (`meta.json` SHA-256 and retrieval time);
- build parameters (window, `asof`, format), gbgrid version, git commit, Python and pyarrow versions;
- the validation status of each table;
- source licences and attribution text.

`gbgrid verify <manifest>` recomputes checksums and row counts. Release directories also carry `SHA256SUMS` and `ATTRIBUTION.md`.

## Revisions

| Source | Revision behaviour | How it is handled |
|---|---|---|
| Elexon system prices | Recalculated through settlement runs, up to the final dispute run more than a year later; the endpoint returns one version without naming the run | `ex_post_revisable`; periodic `--refresh` vintages |
| NESO constraint breakdown | Refreshed when action tags change post event | `ex_post_revisable`; weekly `--refresh` recommended for the open financial year |
| NESO boundary limits | Rolling republication; historical corrections possible | `--refresh` snapshots; `publication_date` kept per row |
| Elexon WINDFOR / NDF | Each vintage has its own publish time | all returned vintages kept; one retrieval cannot show later changes to a vintage |
| Elexon FUELHH / INDO | Single published value per period in the responses seen | `ex_post_observation` |

To detect revisions, build twice with different `--asof` values and compare.

## Source revisions

- Every job log, `jobs.jsonl` line and build manifest records the exact git commit of the code that ran (`code.git_commit`). A `-dirty` suffix marks uncommitted changes to tracked files.
- A release is built and packaged from one tagged commit, and its manifest points to that commit. The public history starts at the 0.2.0 release commit.
- The raw snapshots were fetched in November 2026 by the development version of the same fetch code, and each records that package version (`0.2.0.dev0`). The fetch path (HTTP client, connectors, snapshot writer) is unchanged in the released code.
- Rebuilding the same raw snapshots gives byte-identical Parquet files. Each release job also re-packages its build and requires byte-identical data and raw archives. The 0.2.0 tables were rebuilt again from the preserved raw snapshots for 0.2.1, on a different operating system, with identical bytes.

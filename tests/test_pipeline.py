import gzip
import hashlib
import json
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from conftest import FakeClient, elexon_router, synthetic_prices

from gbgrid import schemas as S
from gbgrid.cli import main
from gbgrid.io import list_snapshots, read_snapshot
from gbgrid.manifest import verify
from gbgrid.pipeline import DATASETS, fetch_dataset, financial_year, load_table

D = date.fromisoformat


def fetch(name, start, end, paths, client, **kw):
    return fetch_dataset(name, D(start), D(end), paths, client=client, clamp_to_today=False, **kw)


def test_snapshot_preserves_exact_bytes_and_checksum(paths):
    client = FakeClient(elexon_router())
    report = fetch("system_prices", "2026-10-25", "2026-10-25", paths, client)
    snap = list_snapshots(paths.raw / "elexon" / "system_prices" / "settlement_date=2026-10-25")[0]
    meta = json.loads((snap / "meta.json").read_text())
    body = gzip.decompress((snap / "page-0000.json.gz").read_bytes())
    assert hashlib.sha256(body).hexdigest() == meta["pages"][0]["sha256"]
    assert meta["record_count"] == 50 and meta["source_dataset"] == "elexon:DISEBSP"
    assert report["written"] and not report["failed"]
    (snap / "page-0000.json.gz").write_bytes(gzip.compress(body.replace(b"229.0", b"999.0")))
    with pytest.raises(ValueError, match="Checksum mismatch"):
        read_snapshot(snap)


def test_fetch_is_idempotent_and_resumable(paths):
    flaky = FakeClient(elexon_router({"system-prices/2026-10-23": RuntimeError("network down")}))
    first = fetch("system_prices", "2026-10-22", "2026-10-24", paths, flaky)
    assert len(first["written"]) == 2
    assert [f["partition"] for f in first["failed"]] == ["2026-10-23"]
    good = FakeClient(elexon_router())
    second = fetch("system_prices", "2026-10-22", "2026-10-24", paths, good)
    assert good.urls == [u for u in good.urls if "2026-10-23" in u] and len(good.urls) == 1
    assert second["skipped"] == ["2026-10-22", "2026-10-24"] and len(second["written"]) == 1
    third = fetch("system_prices", "2026-10-22", "2026-10-24", paths, FakeClient(elexon_router()))
    assert len(third["skipped"]) == 3 and third["http_requests"] == 0
    reports = list((paths.raw / "elexon" / "system_prices" / "_fetch_reports").glob("*.json"))
    assert len(reports) == 3


def test_empty_source_response_is_reported_not_archived(paths):
    client = FakeClient(lambda url: {"data": []})
    report = fetch("wind_outturn", "2026-10-25", "2026-10-25", paths, client)
    assert report["failed"] and "no records" in report["failed"][0]["error"]
    assert not list_snapshots(paths.raw / "elexon" / "wind_outturn" / "settlement_date=2026-10-25")


def test_refresh_keeps_old_vintage_and_asof_selects_it(paths):
    fetch("system_prices", "2026-11-17", "2026-11-17", paths, FakeClient(lambda u: synthetic_prices("2026-11-17")))
    revised = synthetic_prices("2026-11-17")
    revised["data"][0]["systemSellPrice"] = revised["data"][0]["systemBuyPrice"] = 1234.0
    fetch("system_prices", "2026-11-17", "2026-11-17", paths, FakeClient(lambda u: revised), refresh=True)
    snaps = list_snapshots(paths.raw / "elexon" / "system_prices" / "settlement_date=2026-11-17")
    assert len(snaps) == 2
    latest, *_ = load_table("system_prices", paths.raw)
    assert latest.column("system_sell_price_gbp_mwh")[0].as_py() == 1234.0
    first_time = json.loads((snaps[0] / "meta.json").read_text())["retrieved_at_utc"]
    old, *_ = load_table("system_prices", paths.raw, asof=first_time)
    assert old.column("system_sell_price_gbp_mwh")[0].as_py() == 51.0


def _fetch_pilot(paths):
    client = FakeClient(elexon_router())
    for name in ("system_prices", "wind_outturn", "demand_outturn"):
        fetch(name, "2026-10-25", "2026-10-25", paths, client)
    for name in ("wind_forecast", "demand_forecast"):
        # look-back publish days other than 2026-10-24 have no fixture: reported as failures
        report = fetch(name, "2026-10-24", "2026-10-24", paths, client)
        assert len(report["written"]) == 1
    fetch("boundary_limits", "2026-10-25", "2026-10-25", paths, client)
    fetch("constraint_costs", "2025-04-01", "2025-04-02", paths, client)


def test_build_validate_manifest_and_reproducibility(paths, tmp_path):
    _fetch_pilot(paths)
    out1, out2 = tmp_path / "build1", tmp_path / "build2"
    args = ["build", "--raw-dir", str(paths.raw)]
    assert main(args + ["--out-dir", str(out1)]) == 0
    assert main(args + ["--out-dir", str(out2)]) == 0
    m1 = json.loads((out1 / "manifest.json").read_text())
    m2 = json.loads((out2 / "manifest.json").read_text())
    assert set(m1["tables"]) == set(S.TABLES)
    assert m1["content_fingerprint"] == m2["content_fingerprint"]  # byte-identical rebuild
    assert {f["path"]: f["sha256"] for f in m1["files"]} == {f["path"]: f["sha256"] for f in m2["files"]}
    assert all(v["status"] != "fail" for v in m1["validation"])
    assert verify(out1 / "manifest.json") == []
    report = json.loads((out1 / "validation_report.json").read_text())
    prices = next(r for r in report["reports"] if r["table"] == "system_prices")
    assert {c["name"]: c["status"] for c in prices["checks"]}["utc_matches_gb_calendar"] == "pass"
    # tampering is detected
    victim = out1 / m1["files"][0]["path"]
    victim.write_bytes(victim.read_bytes() + b"x")
    assert any("sha256 mismatch" in p for p in verify(out1 / "manifest.json"))
    assert main(["verify", str(out1 / "manifest.json")]) == 2


def test_parquet_round_trip_types(paths, tmp_path):
    _fetch_pilot(paths)
    assert main(["build", "system_prices", "wind_forecast", "--raw-dir", str(paths.raw),
                 "--out-dir", str(tmp_path / "o")]) == 0
    t = pq.read_table(tmp_path / "o" / "system_prices" / "system_prices_2026.parquet")
    assert t.schema.equals(S.SYSTEM_PRICES.arrow_schema(), check_metadata=False)
    assert t.schema.field("start_time_utc").type == pa.timestamp("us", tz="UTC")
    assert t.num_rows == 50
    w = pq.read_table(tmp_path / "o" / "wind_forecast")
    assert set(w.column("information_class").to_pylist()) == {S.FORECAST_PUBLISHED}


def test_incomplete_settlement_day_fails_loudly(paths, tmp_path):
    fetch("system_prices", "2026-11-17", "2026-11-17", paths,
          FakeClient(lambda u: synthetic_prices("2026-11-17", drop_period=20)))
    code = main(["build", "system_prices", "--raw-dir", str(paths.raw), "--out-dir", str(tmp_path / "o")])
    assert code == 2
    report = json.loads((tmp_path / "o" / "validation_report.json").read_text())
    checks = {c["name"]: c for c in report["reports"][0]["checks"]}
    assert checks["settlement_day_complete"]["status"] == "fail"
    assert checks["settlement_day_complete"]["detail"]["incomplete"]["2026-11-17"]["missing"] == [20]


def test_window_gap_is_reported(paths, tmp_path):
    fetch("system_prices", "2026-11-17", "2026-11-17", paths, FakeClient(lambda u: synthetic_prices("2026-11-17")))
    base = ["build", "system_prices", "--raw-dir", str(paths.raw), "--start", "2026-11-16", "--end", "2026-11-17"]
    assert main(base + ["--out-dir", str(tmp_path / "a")]) == 2
    assert main(base + ["--out-dir", str(tmp_path / "b"), "--allow-gaps"]) == 0


def test_release_is_immutable(paths, tmp_path):
    _fetch_pilot(paths)
    out, rel = tmp_path / "processed", tmp_path / "releases"
    assert main(["build", "--raw-dir", str(paths.raw), "--out-dir", str(out)]) == 0
    args = ["release", "--version", "0.0.1-test", "--processed", str(out), "--release-root", str(rel)]
    assert main(args) == 0
    dest = rel / "gb-grid-risk-data-all-v0.0.1-test"  # no build window recorded -> "all"
    assert (dest / "SHA256SUMS").is_file() and (dest / "ATTRIBUTION.md").is_file()
    attribution = (dest / "ATTRIBUTION.md").read_text(encoding="utf-8")
    assert '"Supported by National Energy SO Open Data"' in attribution  # exact statement, not run into the licence
    assert '"Contains BMRS data © Elexon Limited copyright and database right' in attribution
    assert main(args) == 2  # never overwritten


def test_release_artifacts_are_separate_and_verifiable(paths, tmp_path):
    import tarfile
    _fetch_pilot(paths)
    out, rel = tmp_path / "processed", tmp_path / "releases"
    assert main(["build", "system_prices", "boundary_limits", "--raw-dir", str(paths.raw), "--out-dir", str(out),
                 "--start", "2026-10-25", "--end", "2026-10-25", "--full-range", "boundary_limits"]) == 0
    digests = []
    for v in ("0.0.2-a", "0.0.2-b"):
        assert main(["release", "--version", v, "--processed", str(out), "--release-root", str(rel),
                     "--include-raw", "--raw-dir", str(paths.raw), "--archive"]) == 0
        name = f"gb-grid-risk-data-2026-10-25_2026-10-25-v{v}"
        dest, raw, meta = rel / name, rel / f"{name}-raw.tar.gz", rel / f"{name}-publication"
        # data-only folder: no raw snapshots, no publication drafts
        files = {q.relative_to(dest).as_posix() for q in dest.rglob("*") if q.is_file()}
        assert {"README.md", "DATASET_HEALTH.md", "ATTRIBUTION.md", "CITATION.cff", "manifest.json",
                "SHA256SUMS", "docs/data_dictionary.md"} <= files
        assert not any("raw" in f or "publication" in f for f in files)
        card = (dest / "README.md").read_text(encoding="utf-8")
        assert "Contains BMRS data" in card and "Supported by National Energy SO Open Data" in card
        assert "Raj Bhavsar" in card and raw.name in card and "## Report a problem" in card
        hist, snap = card.split("### Rolling-source snapshot", 1)  # rolling source kept out of history
        assert "`boundary_limits`" in snap and "`boundary_limits`" not in hist
        assert "`system_prices`" in hist and "plans or forecasts" not in card
        health = (dest / "DATASET_HEALTH.md").read_text(encoding="utf-8")
        assert "rolling snapshot" in health and "## Missing observations" in health
        kaggle = json.loads((meta / "kaggle_dataset-metadata.json").read_text(encoding="utf-8"))
        assert kaggle["isPrivate"] is True and kaggle["licenses"] == [{"name": "other"}]
        zenodo = json.loads((meta / "zenodo.json").read_text(encoding="utf-8"))
        assert zenodo["metadata"]["creators"] == [{"name": "Bhavsar, Raj", "affiliation":
                                                   "Imperial College London, Department of Chemical Engineering"}]
        # checksums: inside the folder, and one per archive
        for line in (dest / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            digest, rel_path = line.split("  ", 1)
            assert hashlib.sha256((dest / rel_path).read_bytes()).hexdigest() == digest
        for arc in (rel / f"{name}.tar.gz", raw):
            recorded = (rel / f"{arc.name}.sha256").read_text(encoding="utf-8").split()[0]
            assert recorded == hashlib.sha256(arc.read_bytes()).hexdigest()
        manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
        used = {i["snapshot"] for inputs in manifest["inputs"].values() for i in inputs}
        with tarfile.open(raw) as tar:
            packed = {n.rsplit("/", 1)[0][len("raw/"):] for n in tar.getnames()}
        assert packed == used
        digests.append(hashlib.sha256(raw.read_bytes()).hexdigest())
    assert digests[0] == digests[1]  # deterministic raw archive


def test_health_command_writes_markdown(paths, tmp_path):
    _fetch_pilot(paths)
    out = tmp_path / "processed"
    assert main(["build", "--raw-dir", str(paths.raw), "--out-dir", str(out)]) == 0
    assert main(["health", str(out), "--out", str(tmp_path / "h.md")]) == 0
    text = (tmp_path / "h.md").read_text(encoding="utf-8")
    for section in ("## Validation", "## Coverage by table and year", "## Duplicate handling",
                    "## Forecast vintage coverage", "## Known limitations"):
        assert section in text


def test_partition_plans():
    assert financial_year(D("2025-03-31")) == "2024-2025"
    assert financial_year(D("2025-04-01")) == "2025-2026"
    plan = DATASETS["wind_forecast"].partitions(None, D("2026-10-22"), D("2026-10-28"), None)
    assert plan[0] == "2026-10-19" and plan[-1] == "2026-10-28"
    clamped = DATASETS["system_prices"].partitions(None, D("2026-10-22"), D("2030-01-01"), D("2026-11-18"))
    assert clamped[-1] == "2026-11-17"


def test_exact_duplicates_dropped_but_conflicts_fail(paths, tmp_path):
    dup = synthetic_prices("2026-11-17")
    dup["data"].append(dict(dup["data"][5]))  # exact duplicate record (seen in real NDF responses)
    fetch("system_prices", "2026-11-17", "2026-11-17", paths, FakeClient(lambda u: dup))
    assert main(["build", "system_prices", "--raw-dir", str(paths.raw), "--out-dir", str(tmp_path / "a")]) == 0
    report = json.loads((tmp_path / "a" / "validation_report.json").read_text())
    checks = {c["name"]: c for c in report["reports"][0]["checks"]}
    assert checks["exact_duplicate_source_records_removed"]["detail"]["removed"] == 1
    assert report["reports"][0]["rows"] == 48
    conflict = synthetic_prices("2026-11-18")
    conflict["data"].append({**conflict["data"][5], "systemSellPrice": -999.0})
    fetch("system_prices", "2026-11-18", "2026-11-18", paths, FakeClient(lambda u: conflict))
    assert main(["build", "system_prices", "--raw-dir", str(paths.raw), "--out-dir", str(tmp_path / "b")]) == 2


def test_full_range_ignores_window_for_rolling_sources(paths, tmp_path):
    _fetch_pilot(paths)
    out = tmp_path / "full"
    # --full-range builds boundary_limits over every archived data date, whatever the window
    code = main(["build", "system_prices", "boundary_limits", "--start", "2026-10-25", "--end", "2026-10-25",
                 "--full-range", "boundary_limits", "--raw-dir", str(paths.raw), "--out-dir", str(out)])
    assert code == 0
    report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
    assert report["parameters"]["full_range"] == ["boundary_limits"]
    rows = {r["table"]: r["rows"] for r in report["reports"]}
    full, _, _ = load_table("boundary_limits", paths.raw)
    assert rows["boundary_limits"] == full.num_rows > 0
    assert rows["system_prices"] == 50
    with pytest.raises(SystemExit):
        main(["build", "system_prices", "--full-range", "boundary_limits", "--raw-dir", str(paths.raw),
              "--out-dir", str(tmp_path / "bad")])


def test_release_refuses_without_source_checkout(paths, tmp_path, monkeypatch, capsys):
    import gbgrid.cli as cli
    _fetch_pilot(paths)
    out = tmp_path / "processed"
    assert main(["build", "--raw-dir", str(paths.raw), "--out-dir", str(out)]) == 0
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path / "not-a-checkout")
    monkeypatch.chdir(tmp_path)
    assert main(["release", "--version", "0.0.3", "--processed", str(out), "--release-root", str(tmp_path / "r")]) == 2
    assert "source checkout" in capsys.readouterr().err
    assert not (tmp_path / "r").exists()

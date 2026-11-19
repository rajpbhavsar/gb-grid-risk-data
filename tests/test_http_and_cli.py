"""v0.1 integration tests, adapted to the immutable snapshot archive and Parquet output."""
import json

import pyarrow.parquet as pq
from conftest import FakeClient, synthetic_prices

from gbgrid.cli import main
from gbgrid.io import list_snapshots, read_snapshot
from gbgrid.sources import elexon, neso


def test_archive_and_build_prices(tmp_path):
    client = FakeClient(lambda url: synthetic_prices("2026-11-17"))
    written = elexon.fetch_prices("2026-11-17", "2026-11-17", tmp_path, client=client)
    assert len(written) == 1
    assert main(["build", "--raw-dir", str(tmp_path), "--out-dir", str(tmp_path / "processed")]) == 0
    table = pq.read_table(tmp_path / "processed" / "system_prices" / "system_prices_2026.parquet")
    assert table.num_rows == 48
    assert (tmp_path / "processed" / "manifest.json").exists()


def test_neso_paginates_and_normalises(tmp_path):
    import urllib.parse

    def respond(url):
        off = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["offset"][0])
        records = [{"Publication Date": "2026-06-24", "Data Date": f"2026-01-{i + 1:02d}",
                    "B6_Actual": 4000 + i, "B6_Forecast": 5000 + i} for i in range(3)]
        return {"success": True, "result": {"total": 3, "records": records[off:off + 2]}}

    client = FakeClient(respond)
    path = neso.fetch_boundaries(tmp_path, limit=2, client=client)
    snap = read_snapshot(path)
    assert len(snap.pages) == 2 and sum(len(p["result"]["records"]) for p in snap.pages) == 3
    assert main(["build", "--raw-dir", str(tmp_path), "--out-dir", str(tmp_path / "processed")]) == 0
    table = pq.read_table(tmp_path / "processed" / "boundary_limits" / "boundary_limits_2026.parquet")
    assert table.num_rows == 6
    manifest = json.loads((tmp_path / "processed" / "manifest.json").read_text())
    assert manifest["sources"]["neso"]["attribution"] == "Supported by National Energy SO Open Data"
    assert list_snapshots(path.parent) == [path]

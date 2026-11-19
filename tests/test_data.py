import hashlib
import io
import tarfile

import pytest
from test_pipeline import _fetch_pilot

from gbgrid.cli import main
from gbgrid.data import available, fetch, read, verify_release


@pytest.fixture
def built(paths, tmp_path):
    _fetch_pilot(paths)
    out = tmp_path / "gb-grid-risk-data-test"
    assert main(["build", "--raw-dir", str(paths.raw), "--out-dir", str(out)]) == 0
    return out


def test_read_filters_by_date_year_and_columns(built):
    assert available(built)["system_prices"] == [2026]
    day = read("system_prices", built, start="2026-10-25", end="2026-10-25")
    assert len(day) == 50  # the 50-period clock-change day
    assert read("system_prices", built, start="2026-10-26").empty
    cols = read("system_prices", built, columns=["start_time_utc", "system_sell_price_gbp_mwh"])
    assert list(cols.columns) == ["start_time_utc", "system_sell_price_gbp_mwh"]
    wind = read("wind_forecast", built, start="2026-10-24", end="2026-10-24")  # UTC date of hourly targets
    assert len(wind) and (wind["start_time_utc"].dt.date.astype(str) == "2026-10-24").all()
    with pytest.raises(FileNotFoundError):
        read("system_prices", built, years=[2019])
    with pytest.raises(ValueError):
        read("system_prices", built, start="2026-10-26", end="2026-10-25")


def _release(built, root, version="9.9.9"):
    assert main(["release", "--version", version, "--processed", str(built), "--release-root", str(root),
                 "--archive"]) == 0
    arc = next(root.glob(f"*-v{version}.tar.gz"))
    return arc, (root / f"{arc.name}.sha256").read_text(encoding="utf-8").split()[0]


def test_fetch_verifies_extracts_caches_and_repairs(built, tmp_path):
    arc, sha = _release(built, tmp_path / "rel")
    assert sha == hashlib.sha256(arc.read_bytes()).hexdigest()
    cache = tmp_path / "cache"
    root = fetch(str(arc), sha, cache_dir=cache)
    assert (root / "manifest.json").is_file() and len(read("system_prices", root)) == 50
    assert verify_release(root) == []
    assert fetch(arc.as_uri(), sha, cache_dir=cache) == root  # file:// URL, served from the verified cache
    victim = next(root.glob("system_prices/*.parquet"))
    good = victim.read_bytes()
    victim.write_bytes(b"corrupted")
    assert verify_release(root) == [f"checksum mismatch: {victim.relative_to(root).as_posix()}"]
    with pytest.raises(ValueError, match="failed verification"):
        fetch(str(arc), sha, cache_dir=cache, repair=False)
    root2 = fetch(str(arc), sha, cache_dir=cache)  # default: re-extract a damaged cache
    assert root2 == root and victim.read_bytes() == good and verify_release(root) == []
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        fetch(str(arc), "0" * 64, cache_dir=tmp_path / "other")
    assert not (tmp_path / "other" / ("0" * 16)).exists()


def _bad_archive(tmp_path, member, payload=b"x"):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        if member.isfile():
            member.size = len(payload)
            tar.addfile(member, io.BytesIO(payload))
        else:
            tar.addfile(member)
    arc = tmp_path / "bad.tar.gz"
    arc.write_bytes(buf.getvalue())
    return arc, hashlib.sha256(buf.getvalue()).hexdigest()


def _member(name, kind=tarfile.REGTYPE, link=""):
    m = tarfile.TarInfo(name)
    m.type, m.linkname = kind, link
    return m


@pytest.mark.parametrize("member", [
    _member("/etc/escape.txt"), _member("../escape.txt"), _member("ok/../../escape.txt"),
    _member(r"..\escape.txt"), _member("C:/escape.txt"),
    _member("link", tarfile.SYMTYPE, "/etc/passwd"), _member("hard", tarfile.LNKTYPE, "x"),
    _member("fifo", tarfile.FIFOTYPE), _member("dev", tarfile.CHRTYPE),
], ids=["absolute", "parent", "nested-parent", "backslash", "drive", "symlink", "hardlink", "fifo", "device"])
def test_fetch_refuses_unsafe_archive_members(tmp_path, member):
    arc, sha = _bad_archive(tmp_path, member)
    with pytest.raises(ValueError, match="Unsafe path|Unsupported member"):
        fetch(str(arc), sha, cache_dir=tmp_path / "c")
    assert not (tmp_path / "escape.txt").exists() and not (tmp_path / "c" / sha[:16]).exists()


def test_data_archive_is_byte_reproducible(built, tmp_path):
    a, sha_a = _release(built, tmp_path / "one")
    b, sha_b = _release(built, tmp_path / "two")
    assert a.name == b.name and sha_a == sha_b

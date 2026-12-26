"""Run the README's Python blocks, in order and unchanged, against a real data archive.

    python tests/readme_quickstart.py --readme README.md --archive <data .tar.gz> --sha256 <hex> --work <dir>

The README's download URL is replaced by the local archive, so its checksum is tested without a
second download. The first block reads the folder by its released name, so the extracted folder is also exposed under
that name. Used by ``hpc/jobs/60_python_matrix.pbs``; not collected by pytest.
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

from gbgrid.data import fetch, verify_release


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--readme", required=True)
    ap.add_argument("--archive", required=True)
    ap.add_argument("--sha256", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    blocks = re.findall(r"```python\n(.*?)```", Path(a.readme).read_text(encoding="utf-8"), re.S)
    assert len(blocks) >= 3, f"expected the README's Python blocks, found {len(blocks)}"
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    os.chdir(work)
    url = Path(a.archive).resolve().as_uri()
    folder = fetch(url, a.sha256, cache_dir=work / "cache")
    assert verify_release(folder) == []
    named = re.search(r'read_parquet\("([^"/]+)/', blocks[0]).group(1)  # e.g. gb-grid-risk-data-2025-v0.2.0
    if not Path(named).exists():
        Path(named).symlink_to(folder, target_is_directory=True)
    released = re.compile(r'https://github\.com/\S+?/' + re.escape(Path(a.archive).name))
    assert any(released.search(b) for b in blocks), f"the README does not link {Path(a.archive).name}"
    blocks = [released.sub(url, b) for b in blocks]
    os.environ["GBGRID_CACHE"] = str(work / "cache")
    ns: dict = {"__name__": "__main__"}
    for i, block in enumerate(blocks, 1):
        exec(compile(block, f"README python block {i}", "exec"), ns)  # noqa: S102
    assert len(ns["prices"]) == 17520, len(ns["prices"])
    assert len(ns["january"]) == 1488, len(ns["january"])
    report = ns["report"]
    assert report["mode"] == "predictive" and report["leakage_check"].startswith("passed")
    assert all(s["coverage"] == 1.0 for s in report["sources"].values()), report["sources"]
    print(f"README quickstart OK: {len(blocks)} blocks; {len(ns['prices'])} periods; "
          f"8 Jan 2025 coverage {[s['coverage'] for s in report['sources'].values()]}")


if __name__ == "__main__":
    main()

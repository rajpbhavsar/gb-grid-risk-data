"""Execute hpc/scripts/build_and_promote.sh against a stub `gbgrid` and check the exact argv.

`bash -n` cannot catch wrong-but-valid shell (e.g. a literal "\\n" that becomes an extra
argument), so the script is run for real on Linux (CX3, CI). Skipped on Windows, where
`bash` may resolve to WSL.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STUB = """#!/bin/bash
printf '%s\\n' "$@" > "$GBGRID_FAKE_LOG.$1"
if [ "$1" = build ]; then
  while [ $# -gt 0 ]; do [ "$1" = --out-dir ] && out="$2"; shift; done
  mkdir -p "$out" && echo report > "$out/validation_report.md" && echo '{}' > "$out/manifest.json"
fi
exit 0
"""

pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("bash") or not shutil.which("rsync"),
                                reason="needs Linux bash and rsync")


def _run(tmp_path, **extra):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gbgrid").write_text(STUB)
    (bin_dir / "gbgrid").chmod(0o755)
    raw = tmp_path / "raw"
    (raw / "elexon").mkdir(parents=True)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "START": "2025-01-01", "END": "2025-12-31",
           "LABEL": "t", "TMPDIR": str(tmp_path / "tmp"), "GBGRID_RAW_DIR": str(raw),
           "GBGRID_PROCESSED_DIR": str(tmp_path / "processed"), "GBGRID_LOG_DIR": str(tmp_path / "logs"),
           "GBGRID_FAKE_LOG": str(tmp_path / "argv"), **extra}
    (tmp_path / "tmp").mkdir()
    res = subprocess.run(["bash", str(ROOT / "hpc/scripts/build_and_promote.sh")], env=env,
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return (tmp_path / "argv.build").read_text().split("\n")[:-1]


def test_build_and_promote_passes_exact_arguments(tmp_path):
    argv = _run(tmp_path, FULL_RANGE="boundary_limits")
    work = str(tmp_path / "tmp" / "gbgrid-t")
    assert argv == ["build", "all", "--start", "2025-01-01", "--end", "2025-12-31", "--raw-dir", f"{work}/raw",
                    "--out-dir", f"{work}/out", "--full-range", "boundary_limits"]
    assert (tmp_path / "processed" / "t" / "manifest.json").is_file()


def test_build_and_promote_defaults_and_dataset_selection(tmp_path):
    argv = _run(tmp_path, DATASETS="system_prices wind_outturn")
    assert argv[:3] == ["build", "system_prices", "wind_outturn"] and "--full-range" not in argv

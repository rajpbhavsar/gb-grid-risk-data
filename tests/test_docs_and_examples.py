import importlib.util
import json
import sys
from pathlib import Path

import pytest

from gbgrid.cli import main
from gbgrid.schemas import TABLES, markdown_tables

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_DOCS = ["data_dictionary.md", "methodology.md", "data_quality.md", "provenance.md",
                 "licensing.md", "hpc_setup.md"]


def test_required_documents_exist():
    for doc in REQUIRED_DOCS:
        assert (ROOT / "docs" / doc).is_file(), doc
    for f in ("README.md", "CITATION.cff", "CHANGELOG.md", "LICENSE"):
        assert (ROOT / f).is_file(), f


def test_data_dictionary_matches_schemas():
    text = (ROOT / "docs" / "data_dictionary.md").read_text(encoding="utf-8")
    assert markdown_tables().strip() in text, "regenerate with: gbgrid schema"
    for name in TABLES:
        assert f"`{name}`" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_hpc_scripts_use_lf_and_pbs():
    for path in list((ROOT / "hpc").rglob("*.sh")) + list((ROOT / "hpc").rglob("*.pbs")):
        assert b"\r\n" not in path.read_bytes(), path
    for job in (ROOT / "hpc" / "jobs").glob("*.pbs"):
        text = job.read_text()
        assert "#PBS -l select=1:ncpus=" in text and "#SBATCH" not in text and "#PBS -q" not in text
        assert "ngpus" not in text


def _load_example(name):
    sys.path.insert(0, str(ROOT / "examples"))
    spec = importlib.util.spec_from_file_location(name, ROOT / "examples" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def built(paths, tmp_path):
    from test_pipeline import _fetch_pilot
    _fetch_pilot(paths)
    out = tmp_path / "processed"
    assert main(["build", "--raw-dir", str(paths.raw), "--out-dir", str(out)]) == 0
    return out


def test_examples_run_on_fixture_build(built, tmp_path):
    ex1 = _load_example("01_imbalance_price_extremes")
    from gbgrid.data import read
    summary = ex1.summarise(read("system_prices", built))
    assert summary["periods"] == 50
    ex2 = _load_example("02_price_vs_wind_demand_asof")
    panel = ex2.build_panel(built)
    published = panel["wind_forecast_published_utc"].dropna()
    assert (published <= panel.loc[published.index, "decision_time_utc"]).all()
    json.dumps(ex2.summarise(panel))
    ex3 = _load_example("03_constraint_costs_and_boundaries")
    json.dumps({"daily": ex3.daily(built), "weekly": ex3.weekly(built)})


def test_example_figure_renders(built, tmp_path):
    pytest.importorskip("matplotlib", reason="figures need the [examples] extra")
    _load_example("01_imbalance_price_extremes")  # puts examples/ on sys.path
    from gbgrid.data import read
    from _figures import price_and_wind_figure
    price_and_wind_figure(read("system_prices", built), read("wind_outturn", built), tmp_path / "f.png")
    assert (tmp_path / "f.png").stat().st_size > 10_000


def test_case_study_runs_on_fixture_day(built, tmp_path):
    pytest.importorskip("matplotlib", reason="figures need the [examples] extra")
    from datetime import date
    cs = _load_example("case_study_2025_01_08")
    obs, summary = cs.compute(built, date(2026, 10, 25))  # the fixture's settlement day
    assert summary["periods"] == 50 and summary["price"]["max"] >= summary["price"]["median"]
    assert set(summary["forecast_coverage_by_decision_time"]) == {"D-1 09:00 UTC", "D 06:00 UTC", "D 12:00 UTC"}
    issued = obs["ndf_issued | D 12:00 UTC"].dropna()  # whatever was selected must predate the decision
    assert (issued <= cs.decision_times(date(2026, 10, 25))["D 12:00 UTC"]).all()
    cs.figure(obs, date(2026, 10, 25), tmp_path / "cs.png")
    assert (tmp_path / "cs.png").stat().st_size > 10_000
    json.dumps(summary, default=str)


def test_notebooks_run_on_fixture_build(built):
    pytest.importorskip("matplotlib", reason="notebooks need the [examples] extra")
    spec = importlib.util.spec_from_file_location("run_notebooks", ROOT / "notebooks" / "run_notebooks.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    ns1 = runner.run(ROOT / "notebooks" / "01_balancing_prices_2025.ipynb", built)
    assert len(ns1["prices"]) == 50 and "negative_share" in ns1["monthly"]
    ns2 = runner.run(ROOT / "notebooks" / "02_forecast_vintages_asof.ipynb", built)
    assert ns2["report"]["leakage_check"].startswith("passed")
    feats = ns2["features"]
    chosen = feats["demand_forecast_available_at_utc"].notna()
    assert (feats.loc[chosen, "demand_forecast_available_at_utc"] <= feats.loc[chosen, "decision_time_utc"]).all()
    for nb in (ROOT / "notebooks").glob("*.ipynb"):  # committed without outputs
        cells = json.loads(nb.read_text(encoding="utf-8"))["cells"]
        assert all(not c.get("outputs") for c in cells if c["cell_type"] == "code")

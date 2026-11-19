"""Run the notebooks' code cells top to bottom without Jupyter (used by the tests and the CX3 analysis job).

    python notebooks/run_notebooks.py --data <release-or-build-folder> [notebook.ipynb ...]

Uses a non-interactive matplotlib backend. Stops at the first failing cell.
"""
from __future__ import annotations

import argparse
import json
import os
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(path: str | Path, data: str | Path) -> dict:
    os.environ["GBGRID_DATA"] = str(data)
    os.environ["MPLBACKEND"] = "Agg"
    try:  # force it even if matplotlib was imported earlier with an interactive default
        import matplotlib
        matplotlib.use("Agg", force=True)
    except ImportError:
        pass
    warnings.filterwarnings("ignore", message="FigureCanvasAgg is non-interactive")
    namespace: dict = {"__name__": "__main__"}
    cells = json.loads(Path(path).read_text(encoding="utf-8"))["cells"]
    for i, cell in enumerate(cells):
        if cell["cell_type"] == "code":
            exec(compile("".join(cell["source"]), f"{Path(path).name}[cell {i}]", "exec"), namespace)  # noqa: S102
    return namespace


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("notebooks", nargs="*")
    a = ap.parse_args()
    for nb in a.notebooks or sorted(HERE.glob("*.ipynb")):
        run(nb, a.data)
        print(f"ok {Path(nb).name}")


if __name__ == "__main__":
    main()

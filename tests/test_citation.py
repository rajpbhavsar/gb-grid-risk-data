"""CITATION.cff: required fields, sole author, version kept in step with the package (no YAML dependency)."""
import re
from pathlib import Path

import gbgrid

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / "CITATION.cff").read_text(encoding="utf-8")


def _field(name):
    m = re.search(rf"^{name}:\s*(.+)$", TEXT, re.M)
    return m.group(1).strip().strip('"') if m else None


def test_required_fields_and_version():
    assert _field("cff-version") == "1.2.0"
    for key in ("message", "title", "type", "license", "version"):
        assert _field(key), key
    assert _field("version") == gbgrid.__version__
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{gbgrid.__version__}"' in pyproject


def test_sole_author_and_no_placeholders():
    authors = TEXT.split("authors:", 1)[1].split("keywords:", 1)[0]
    assert authors.count("family-names:") == 1 and "family-names: Bhavsar" in authors
    assert "given-names: Raj" in authors and "Imperial College London" in authors
    lowered = TEXT.lower()
    for word in ("claude", "anthropic", "openai", "chatgpt", "contributors", "todo", "<", "orcid: \"\""):
        assert word not in lowered, word

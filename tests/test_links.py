"""Relative links in the README, CONTRIBUTING and docs must point at files that exist in the repository."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _documents():
    yield ROOT / "README.md"
    yield ROOT / "CONTRIBUTING.md"
    yield from sorted((ROOT / "docs").glob("*.md"))


def test_relative_links_resolve():
    broken = []
    for doc in _documents():
        for target in LINK.findall(doc.read_text(encoding="utf-8")):
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue  # external URL or same-page anchor
            path = (doc.parent / target.split("#", 1)[0]).resolve()
            if not path.exists():
                broken.append(f"{doc.relative_to(ROOT)} -> {target}")
    assert not broken, broken


def test_landing_page_has_no_placeholder_links_or_em_dashes():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "—" not in text
    assert not re.search(r"\]\((<|TODO|https?://example)", text)
    assert "<owner>" not in text and "<kaggle" not in text

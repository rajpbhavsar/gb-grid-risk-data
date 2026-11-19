"""Shared offline test helpers. No test touches the network."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pytest

from gbgrid.http import HttpResult
from gbgrid.settlement import period_start_utc, periods_in_day

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeClient:
    """Drop-in for HttpClient: routes URLs to a responder returning JSON-able objects."""

    def __init__(self, responder: Callable[[str], object]):
        self.responder = responder
        self.urls: list[str] = []

    @property
    def request_count(self) -> int:
        return len(self.urls)

    def get(self, url: str) -> HttpResult:
        self.urls.append(url)
        body = self.responder(url)
        return HttpResult(url=url, status=200, body=json.dumps(body).encode(), headers={})


def synthetic_prices(day: str, drop_period: int | None = None) -> dict:
    """SYNTHETIC test response with a calendar-correct number of periods (tests only)."""
    d = date.fromisoformat(day)
    rows = []
    for p in range(1, periods_in_day(d) + 1):
        if p == drop_period:
            continue
        start = period_start_utc(d, p).isoformat().replace("+00:00", "Z")
        price = float(50 + p - 30 * (p % 7 == 0))  # includes negative values
        rows.append({"settlementDate": day, "settlementPeriod": p, "startTime": start,
                     "createdDateTime": start, "systemSellPrice": price, "systemBuyPrice": price,
                     "netImbalanceVolume": -10.0 + p})
    return {"metadata": {"datasets": ["DISEBSP"]}, "data": rows}


def elexon_router(overrides: dict[str, object] | None = None) -> Callable[[str], object]:
    """Real fixtures for 2026-10-25 and the 2026-10-24 publish day; synthetic prices otherwise."""
    overrides = overrides or {}

    def respond(url: str):
        for key, value in overrides.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                return value
        if "system-prices/2026-10-25" in url:
            return load_fixture("elexon_system_prices_2026-10-25.json")
        if "system-prices/" in url:
            return synthetic_prices(url.split("system-prices/")[1][:10])
        if "FUELHH" in url and "2026-10-25" in url:
            return load_fixture("elexon_fuelhh_wind_2026-10-25.json")
        if "demand/outturn" in url and "2026-10-25" in url:
            return load_fixture("elexon_demand_outturn_2026-10-25.json")
        if "WINDFOR" in url and "publishDateTimeFrom=2026-10-24" in url:
            return load_fixture("elexon_windfor_2026-10-24_excerpt.json")
        if "NDF" in url and "publishDateTimeFrom=2026-10-24" in url:
            return load_fixture("elexon_ndf_2026-10-24_excerpt.json")
        if "datastore_search" in url and "aa9d4303" in url:
            return load_fixture("neso_boundary_excerpt.json")
        if "package_show" in url:
            return {"success": True, "result": {"resources": [
                {"id": "6afe1c2b-6d70-4e76-8e74-0952b0a2beab", "name": "Constraint Breakdown 2025-2026",
                 "datastore_active": True}]}}
        if "datastore_search" in url and "6afe1c2b" in url:
            return load_fixture("neso_constraint_breakdown_2025-2026_excerpt.json")
        return {"data": []}

    return respond


@pytest.fixture
def paths(tmp_path):
    from gbgrid.config import Paths
    return Paths.from_env(root=tmp_path / "data", env={})

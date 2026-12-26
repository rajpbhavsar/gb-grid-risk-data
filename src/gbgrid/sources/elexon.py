"""Elexon Insights (BMRS) API connectors.

No API key is required for these endpoints. Requests are made one settlement
date or one UTC publish day at a time, so a backfill is naturally chunked and
resumable. Licence: Elexon BMRS data licence; see docs/licensing.md.
"""
from __future__ import annotations

from datetime import date, timedelta

from ..http import HttpClient, HttpResult

BASE = "https://data.elexon.co.uk/bmrs/api/v1"


def system_prices_url(day: str) -> str:
    """DISEBSP: system prices for one settlement date (the response does not identify the settlement run)."""
    return f"{BASE}/balancing/settlement/system-prices/{day}?format=json"


def fuelhh_wind_url(day: str) -> str:
    return (f"{BASE}/datasets/FUELHH?settlementDateFrom={day}&settlementDateTo={day}"
            f"&fuelType=WIND&format=json")


def demand_outturn_url(day: str) -> str:
    return f"{BASE}/demand/outturn?settlementDateFrom={day}&settlementDateTo={day}&format=json"


def publish_window_url(dataset: str, day: str) -> str:
    """URL for the vintages of a forecast dataset published during one UTC day."""
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    return (f"{BASE}/datasets/{dataset}?publishDateTimeFrom={day}T00:00:00Z"
            f"&publishDateTimeTo={nxt}T00:00:00Z&format=json")


def fetch_one(client: HttpClient, url: str) -> list[HttpResult]:
    result = client.get(url)
    body = result.json()
    data = body.get("data") if isinstance(body, dict) else body
    if not isinstance(data, list):
        raise ValueError(f"Unexpected Elexon response shape from {url}")
    return [result]


def fetch_prices(start: str, end: str, raw_dir, max_days: int = 31, client: HttpClient | None = None):
    """v0.1-compatible wrapper: archive system prices for an inclusive date range."""
    from ..config import Paths
    from ..pipeline import fetch_dataset

    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 1 <= (last - first).days + 1 <= max_days:
        raise ValueError(f"Choose 1 to {max_days} inclusive dates")
    paths = Paths.from_env(env={"GBGRID_RAW_DIR": str(raw_dir)})
    report = fetch_dataset("system_prices", first, last, paths, client=client, clamp_to_today=False)
    if report["failed"]:
        raise ValueError(f"Failed partitions: {report['failed']}")
    return report["written"]

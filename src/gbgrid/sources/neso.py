"""NESO Data Portal (CKAN) connectors.

Licence: NESO Open Data Licence; attribution "Supported by National Energy SO
Open Data". See docs/licensing.md.
"""
from __future__ import annotations

import re
from urllib.parse import urlencode

from ..http import HttpClient, HttpResult

API = "https://api.neso.energy/api/3/action"
ENDPOINT = f"{API}/datastore_search"
RESOURCE_ID = "aa9d4303-b7ec-4881-be07-16bad8824ab6"   # network congestion forecast & actual
BOUNDARY_PACKAGE_ID = "a30dacc7-af6e-465b-ad96-eb2383376ac9"
CONSTRAINT_PACKAGE_ID = "fb56b46e-cef3-4eb8-9294-0ca19769b7eb"   # constraint breakdown costs & volume
SOURCE_PAGE = ("https://www.neso.energy/data-portal/operational-transparency-forum-network-"
               "congestion-data/network_congestion_forecast_and_actual_data")
CONSTRAINT_PAGE = "https://www.neso.energy/data-portal/constraint-breakdown"


def datastore_pages(client: HttpClient, resource_id: str, limit: int = 1000,
                    max_records: int = 200_000) -> list[HttpResult]:
    """Page a CKAN DataStore resource in stable ``_id`` order; verify completeness."""
    if not 1 <= limit <= 32000:
        raise ValueError("limit must be 1..32000")
    pages: list[HttpResult] = []
    offset, total, seen = 0, None, 0
    while True:
        url = ENDPOINT + "?" + urlencode({"resource_id": resource_id, "limit": limit,
                                          "offset": offset, "sort": "_id asc"})
        result = client.get(url)
        body = result.json()
        if not body.get("success"):
            raise ValueError(f"CKAN reported failure at offset {offset}")
        page_total = int(body["result"]["total"])
        if total is None:
            total = page_total
            if total > max_records:
                raise ValueError(f"Resource has {total} records > max_records={max_records}; "
                                 "increase explicitly after review")
        elif page_total != total:
            raise ValueError("Resource changed during pagination; retry later")
        records = body["result"]["records"]
        pages.append(result)
        seen += len(records)
        offset += len(records)
        if not records or seen >= total:
            break
    if seen != total:
        raise ValueError(f"Pagination incomplete: {seen} of {total}")
    return pages


def package_resources(client: HttpClient, package_id: str) -> list[dict]:
    body = client.get(f"{API}/package_show?" + urlencode({"id": package_id})).json()
    if not body.get("success"):
        raise ValueError(f"package_show failed for {package_id}")
    return body["result"]["resources"]


_FY = re.compile(r"(20\d\d)\s*[-/]\s*(20\d\d)")


def constraint_resource_ids(client: HttpClient) -> dict[str, str]:
    """Map financial-year label ("2025-2026") to DataStore resource id."""
    out = {}
    for res in package_resources(client, CONSTRAINT_PACKAGE_ID):
        match = _FY.search(res.get("name") or "")
        if match and res.get("datastore_active"):
            out[f"{match.group(1)}-{match.group(2)}"] = res["id"]
    return out


def fetch_boundaries(raw_dir, resource_id: str = RESOURCE_ID, limit: int = 1000,
                     max_records: int = 10000, client: HttpClient | None = None):
    """v0.1-compatible wrapper: archive one full boundary-limit snapshot."""
    from ..http import HttpClient as _Client
    from ..io import write_snapshot

    client = client or _Client()
    pages = datastore_pages(client, resource_id, limit=limit, max_records=max_records)
    return write_snapshot(raw_dir, "neso", "boundary_limits", ("scope", "full_resource"), pages,
                          extra={"source_dataset": f"neso:{resource_id}",
                                 "vintage_status": "latest_accessible_snapshot"})

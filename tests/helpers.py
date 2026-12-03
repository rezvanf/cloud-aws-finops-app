"""Shared test helpers: builders for mocked Cost Explorer / Organizations responses."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

SAMPLE_FIXTURES = ROOT / "tests" / "fixtures" / "sample"

METRICS = ["NetAmortizedCost", "UnblendedCost", "AmortizedCost"]


def metrics(amount: str | float, unblended: str | float | None = None) -> dict[str, Any]:
    a = str(amount)
    u = str(unblended if unblended is not None else amount)
    return {
        "NetAmortizedCost": {"Amount": a, "Unit": "USD"},
        "AmortizedCost": {"Amount": a, "Unit": "USD"},
        "UnblendedCost": {"Amount": u, "Unit": "USD"},
    }


def ce_page(periods: dict[str, list[tuple[list[str], str | float]]], token: str | None = None, estimated: bool = False, names: dict[str, str] | None = None) -> dict[str, Any]:
    ends = {"2026-10-01": "2026-11-01", "2026-11-01": "2026-12-01"}
    page: dict[str, Any] = {
        "ResultsByTime": [
            {
                "TimePeriod": {"Start": start, "End": ends[start]},
                "Total": {},
                "Groups": [{"Keys": keys, "Metrics": metrics(v)} for keys, v in groups],
                "Estimated": estimated and start == "2026-11-01",
            }
            for start, groups in periods.items()
        ],
        "DimensionValueAttributes": [{"Value": k, "Attributes": {"description": v}} for k, v in (names or {}).items()],
    }
    if token:
        page["NextPageToken"] = token
    return page


def total_page(prior: str | float, current: str | float, estimated: bool = False) -> dict[str, Any]:
    return {
        "ResultsByTime": [
            {"TimePeriod": {"Start": "2026-10-01", "End": "2026-11-01"}, "Total": metrics(prior), "Groups": [], "Estimated": False},
            {"TimePeriod": {"Start": "2026-11-01", "End": "2026-12-01"}, "Total": metrics(current), "Groups": [], "Estimated": estimated},
        ]
    }


class MockCEClient:
    """Mimics boto3 ce client: returns scripted pages per query, follows NextPageToken."""

    def __init__(self, pages_by_query: dict[str, list[dict[str, Any]]]) -> None:
        self.pages = pages_by_query
        self.requests: list[dict[str, Any]] = []

    def get_cost_and_usage(self, **req: Any) -> dict[str, Any]:
        from finops_report.sources.fixtures import query_key

        self.requests.append(req)
        key = query_key(req)
        idx = int(req["NextPageToken"].split("-")[1]) if "NextPageToken" in req else 0
        page = dict(self.pages[key][idx])
        if idx + 1 < len(self.pages[key]):
            page["NextPageToken"] = f"tok-{idx + 1}"
        return page


class _Pager:
    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self._pages = pages

    def paginate(self, **_: Any) -> list[dict[str, Any]]:
        return self._pages


class MockOrgClient:
    def __init__(self, accounts_pages: list[list[dict[str, Any]]], payer: str = "111111111111") -> None:
        self._pages = [{"Accounts": p} for p in accounts_pages]
        self._payer = payer

    def describe_organization(self) -> dict[str, Any]:
        return {"Organization": {"Id": "o-test", "MasterAccountId": self._payer}}

    def get_paginator(self, name: str) -> _Pager:
        assert name == "list_accounts"
        return _Pager(self._pages)


def org_account(acct_id: str, name: str, state: str = "ACTIVE", legacy_status_only: bool = False) -> dict[str, Any]:
    raw = {"Id": acct_id, "Name": name, "Email": f"{name}@example.com", "JoinedTimestamp": "2024-01-01T00:00:00+00:00"}
    if legacy_status_only:
        raw["Status"] = state
    else:
        raw["State"] = state
        raw["Status"] = "ACTIVE" if state == "ACTIVE" else "SUSPENDED"
    return raw

"""Cost Explorer (ce:GetCostAndUsage) source.

Three queries per run, each covering both months with MONTHLY granularity:

* ``account_service``     GroupBy LINKED_ACCOUNT + SERVICE, excluding adjustment record types
* ``account_record_type`` GroupBy LINKED_ACCOUNT + RECORD_TYPE, all charges
* ``total``               no GroupBy, the org total used as the reconciliation anchor

All requested metrics come back in each call, so the appendix metrics cost nothing extra.
Each page is one billable request ($0.01 at the time of writing).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any

from ..model import CostData, CostRow
from ..period import ReportPeriod

log = logging.getLogger(__name__)

MAX_PAGES = 500  # defensive stop against a runaway NextPageToken loop


def build_requests(
    period: ReportPeriod, metrics: list[str], adjustment_record_types: list[str]
) -> dict[str, dict[str, Any]]:
    time_period = {"Start": period.prior_start.isoformat(), "End": period.current_end.isoformat()}
    base: dict[str, Any] = {"TimePeriod": time_period, "Granularity": "MONTHLY", "Metrics": list(metrics)}
    account_service: dict[str, Any] = {
        **base,
        "GroupBy": [{"Type": "DIMENSION", "Key": "LINKED_ACCOUNT"}, {"Type": "DIMENSION", "Key": "SERVICE"}],
    }
    if adjustment_record_types:
        account_service["Filter"] = {
            "Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": list(adjustment_record_types)}}
        }
    return {
        "account_service": account_service,
        "account_record_type": {
            **base,
            "GroupBy": [
                {"Type": "DIMENSION", "Key": "LINKED_ACCOUNT"},
                {"Type": "DIMENSION", "Key": "RECORD_TYPE"},
            ],
        },
        "total": dict(base),
    }


def _paginate(client: Any, request: dict[str, Any], query: str) -> Iterator[dict[str, Any]]:
    token: str | None = None
    for page_no in range(1, MAX_PAGES + 1):
        req = dict(request)
        if token:
            req["NextPageToken"] = token
        resp = client.get_cost_and_usage(**req)
        log.debug("ce page fetched", extra={"query": query, "page": page_no})
        yield resp
        token = resp.get("NextPageToken")
        if not token:
            return
    raise RuntimeError(f"Cost Explorer pagination exceeded {MAX_PAGES} pages for {query}")


def _amounts(metrics_block: dict[str, Any], metrics: list[str]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for m in metrics:
        raw = metrics_block.get(m, {}).get("Amount", "0")
        out[m] = Decimal(str(raw))
    return out


def parse_pages(pages: list[dict[str, Any]], metrics: list[str]) -> tuple[list[CostRow], dict[str, str]]:
    """Flatten paged responses into rows. Groups for one period may span several pages."""
    rows: list[CostRow] = []
    names: dict[str, str] = {}
    for resp in pages:
        for attr in resp.get("DimensionValueAttributes", []) or []:
            desc = (attr.get("Attributes") or {}).get("description")
            if attr.get("Value") and desc:
                names[attr["Value"]] = desc
        for result in resp.get("ResultsByTime", []):
            start = date.fromisoformat(result["TimePeriod"]["Start"])
            estimated = bool(result.get("Estimated", False))
            groups = result.get("Groups") or []
            if groups:
                for g in groups:
                    rows.append(CostRow(start, tuple(g["Keys"]), _amounts(g.get("Metrics", {}), metrics), estimated))
            elif result.get("Total"):
                rows.append(CostRow(start, (), _amounts(result["Total"], metrics), estimated))
            else:
                # An empty period (no spend at all) still needs a zero total row.
                rows.append(CostRow(start, (), {m: Decimal("0") for m in metrics}, estimated))
    return rows, names


class CostExplorerSource:
    def __init__(self, client: Any) -> None:
        self._client = client

    def fetch(self, period: ReportPeriod, metrics: list[str], adjustment_record_types: list[str]) -> CostData:
        requests = build_requests(period, metrics, adjustment_record_types)
        results: dict[str, list[CostRow]] = {}
        names: dict[str, str] = {}
        calls = 0
        for query, req in requests.items():
            pages = list(_paginate(self._client, req, query))
            calls += len(pages)
            rows, q_names = parse_pages(pages, metrics)
            names.update(q_names)
            results[query] = rows
            log.info("ce query complete", extra={"query": query, "pages": len(pages), "rows": len(rows)})
        return CostData(
            account_service=results["account_service"],
            account_record_type=results["account_record_type"],
            totals=results["total"],
            account_names=names,
            api_calls=calls,
        )

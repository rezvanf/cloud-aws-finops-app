"""Offline fixture clients and a recorder for raw API responses.

Fixture layout (identical to what ``RecordingCEClient`` writes, so a real run's raw
output can be replayed as a fixture):

    org_describe.json                    describe_organization response
    org_accounts.json                    list of ListAccounts pages
    ce_<query>_page<N>.json              get_cost_and_usage pages per query
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


def query_key(request: dict[str, Any]) -> str:
    keys = [g["Key"] for g in request.get("GroupBy", [])]
    if keys == ["LINKED_ACCOUNT", "SERVICE"]:
        return "account_service"
    if keys == ["LINKED_ACCOUNT", "RECORD_TYPE"]:
        return "account_record_type"
    if not keys:
        return "total"
    return "_".join(k.lower() for k in keys)


def _json_default(o: Any) -> Any:
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return str(o)
    raise TypeError(type(o))


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=_json_default), encoding="utf-8")


class FixtureCEClient:
    """Replays recorded get_cost_and_usage pages; asserts the request period matches."""

    def __init__(self, fixture_dir: Path) -> None:
        self._dir = fixture_dir
        self.calls: list[dict[str, Any]] = []

    def get_cost_and_usage(self, **request: Any) -> dict[str, Any]:
        self.calls.append(request)
        key = query_key(request)
        token = request.get("NextPageToken")
        page_no = int(token.split(":")[1]) if token else 1
        path = self._dir / f"ce_{key}_page{page_no}.json"
        if not path.exists():
            raise FileNotFoundError(f"Missing fixture {path}")
        page = json.loads(path.read_text(encoding="utf-8"))
        periods = [r["TimePeriod"]["Start"] for r in page.get("ResultsByTime", [])]
        start = request["TimePeriod"]["Start"]
        if periods and min(periods) < start:
            raise ValueError(f"Fixture {path.name} covers {min(periods)} but request starts {start}")
        if (self._dir / f"ce_{key}_page{page_no + 1}.json").exists():
            page["NextPageToken"] = f"page:{page_no + 1}"
        else:
            page.pop("NextPageToken", None)
        return page


class _Paginator:
    def __init__(self, pages: list[dict[str, Any]]) -> None:
        self._pages = pages

    def paginate(self, **_: Any) -> list[dict[str, Any]]:
        return self._pages


class FixtureOrgClient:
    def __init__(self, fixture_dir: Path) -> None:
        self._dir = fixture_dir

    def describe_organization(self) -> dict[str, Any]:
        return json.loads((self._dir / "org_describe.json").read_text(encoding="utf-8"))

    def get_paginator(self, name: str) -> _Paginator:
        if name != "list_accounts":
            raise NotImplementedError(name)
        return _Paginator(json.loads((self._dir / "org_accounts.json").read_text(encoding="utf-8")))


class RecordingCEClient:
    """Wraps a real CE client and saves every page for audit evidence and replay."""

    def __init__(self, inner: Any, out_dir: Path) -> None:
        self._inner = inner
        self._dir = out_dir
        self._page_counter: dict[str, int] = {}

    def get_cost_and_usage(self, **request: Any) -> dict[str, Any]:
        resp = self._inner.get_cost_and_usage(**request)
        key = query_key(request)
        n = self._page_counter.get(key, 0) + 1
        self._page_counter[key] = n
        _write(self._dir / f"ce_{key}_page{n}.json", {k: v for k, v in resp.items() if k != "ResponseMetadata"})
        return resp


class RecordingOrgClient:
    def __init__(self, inner: Any, out_dir: Path) -> None:
        self._inner = inner
        self._dir = out_dir

    def describe_organization(self) -> dict[str, Any]:
        resp = self._inner.describe_organization()
        _write(self._dir / "org_describe.json", {k: v for k, v in resp.items() if k != "ResponseMetadata"})
        return resp

    def get_paginator(self, name: str) -> _Paginator:
        pages = [
            {k: v for k, v in p.items() if k != "ResponseMetadata"}
            for p in self._inner.get_paginator(name).paginate()
        ]
        _write(self._dir / "org_accounts.json", pages)
        return _Paginator(pages)

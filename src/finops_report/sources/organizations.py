"""AWS Organizations account enrichment."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from ..model import Account

log = logging.getLogger(__name__)


def _state(raw: dict[str, Any]) -> str:
    # Newer responses carry `State` (ACTIVE, SUSPENDED, PENDING_CLOSURE, CLOSED, ...);
    # older ones only the deprecated `Status`. Prefer State.
    return str(raw.get("State") or raw.get("Status") or "UNKNOWN").upper()


def _joined(raw: dict[str, Any]) -> str:
    ts = raw.get("JoinedTimestamp")
    if isinstance(ts, datetime):
        return ts.date().isoformat()
    return str(ts)[:10] if ts else ""


class OrganizationsSource:
    def __init__(self, client: Any) -> None:
        self._client = client
        self._payer: str | None = None

    def payer_account_id(self) -> str:
        if self._payer is None:
            org = self._client.describe_organization()["Organization"]
            self._payer = str(org.get("MasterAccountId") or org.get("ManagementAccountId") or "")
        return self._payer

    def list_accounts(self) -> list[Account]:
        payer = self.payer_account_id()
        accounts: list[Account] = []
        for page in self._client.get_paginator("list_accounts").paginate():
            for raw in page.get("Accounts", []):
                accounts.append(
                    Account(
                        account_id=raw["Id"],
                        name=raw.get("Name") or raw["Id"],
                        state=_state(raw),
                        email=raw.get("Email", ""),
                        joined=_joined(raw),
                        is_payer=raw["Id"] == payer,
                    )
                )
        log.info("organizations accounts listed", extra={"accounts": len(accounts)})
        return accounts

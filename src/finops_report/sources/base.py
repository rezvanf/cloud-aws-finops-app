"""Source interfaces. A CUR 2.0 / Athena adapter can implement CostSource later."""

from __future__ import annotations

from typing import Protocol

from ..model import Account, CostData
from ..period import ReportPeriod


class AccountSource(Protocol):
    def list_accounts(self) -> list[Account]: ...

    def payer_account_id(self) -> str: ...


class CostSource(Protocol):
    def fetch(self, period: ReportPeriod, metrics: list[str], adjustment_record_types: list[str]) -> CostData: ...

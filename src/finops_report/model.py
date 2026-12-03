"""Typed data model shared by sources, analysis and renderers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

ZERO = Decimal("0")


class Flag(str, Enum):
    SPIKE = "SPIKE"
    DROP = "DROP"
    NEW = "NEW"
    STOPPED = "STOPPED"


@dataclass(frozen=True)
class Account:
    account_id: str
    name: str
    state: str  # ACTIVE | SUSPENDED | PENDING_CLOSURE | CLOSED | FORMER_MEMBER
    email: str = ""
    joined: str = ""
    is_payer: bool = False

    @property
    def is_former_member(self) -> bool:
        return self.state == "FORMER_MEMBER"


@dataclass(frozen=True)
class CostRow:
    """One Cost Explorer group for one period."""

    period_start: date
    keys: tuple[str, ...]
    amounts: dict[str, Decimal]
    estimated: bool = False


@dataclass
class CostData:
    """Everything fetched from the cost source for a report run."""

    account_service: list[CostRow]  # GroupBy LINKED_ACCOUNT, SERVICE (adjustments excluded)
    account_record_type: list[CostRow]  # GroupBy LINKED_ACCOUNT, RECORD_TYPE (all charges)
    totals: list[CostRow]  # no GroupBy: org total per period
    account_names: dict[str, str] = field(default_factory=dict)  # from DimensionValueAttributes
    api_calls: int = 0


@dataclass
class Change:
    prior: Decimal
    current: Decimal

    @property
    def delta(self) -> Decimal:
        return self.current - self.prior

    @property
    def pct(self) -> Decimal | None:
        """Percentage change vs prior; None when prior is zero (undefined)."""
        if self.prior == ZERO:
            return None
        return (self.delta / abs(self.prior)) * Decimal("100")


@dataclass
class ServiceLine:
    service: str
    change: Change
    share: Decimal | None  # share of the account's service spend in the current month (%)
    is_other: bool = False
    rolled_up_count: int = 0  # number of services inside "Other"


@dataclass
class Driver:
    service: str
    delta: Decimal


@dataclass
class AccountReport:
    account: Account
    total: Change  # net total incl. adjustments, headline metric
    service_total: Change  # service spend only (excl. adjustments)
    services: list[ServiceLine]  # top N + Other
    adjustments: dict[str, Change]  # record type -> change
    flag: Flag | None = None
    drivers: list[Driver] = field(default_factory=list)

    def explain(self, currency: str = "USD") -> str:
        """Short variance explanation, e.g. 'Mainly Amazon EC2 (+$13,130), Credits (+$2,000)'."""
        from .render.fmt import money  # noqa: PLC0415

        if not self.drivers:
            return ""
        return "Mainly " + ", ".join(f"{d.service} ({money(d.delta, currency, signed=True)})" for d in self.drivers)

    @property
    def explanation(self) -> str:
        return self.explain()


@dataclass
class CheckResult:
    name: str
    period: str
    expected: Decimal
    actual: Decimal
    passed: bool
    detail: str = ""

    @property
    def difference(self) -> Decimal:
        return self.actual - self.expected


@dataclass
class OrgReport:
    month: str
    month_label: str
    prior_label: str
    metric: str
    currency: str
    provisional: bool
    total: Change
    accounts: list[AccountReport]
    top_services: list[ServiceLine]
    adjustments: dict[str, Change]
    metric_totals: dict[str, Change]  # appendix: each metric's org total
    checks: list[CheckResult]
    payer_account_id: str = ""

    @property
    def reconciled(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def flagged(self) -> list[AccountReport]:
        return [a for a in self.accounts if a.flag is not None]

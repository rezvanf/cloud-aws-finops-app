"""Billing-period arithmetic. Cost Explorer end dates are exclusive."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")


def _add_months(d: date, n: int) -> date:
    idx = d.year * 12 + (d.month - 1) + n
    return date(idx // 12, idx % 12 + 1, 1)


@dataclass(frozen=True)
class ReportPeriod:
    """The target month and the month before it."""

    current_start: date
    current_end: date  # exclusive
    prior_start: date

    @property
    def prior_end(self) -> date:
        return self.current_start

    @property
    def label(self) -> str:
        return self.current_start.strftime("%B %Y")

    @property
    def prior_label(self) -> str:
        return self.prior_start.strftime("%B %Y")

    @property
    def key(self) -> str:
        return self.current_start.strftime("%Y-%m")

    @classmethod
    def from_month(cls, month: str) -> "ReportPeriod":
        m = _MONTH_RE.match(month.strip())
        if not m:
            raise ValueError(f"Month must be YYYY-MM, got {month!r}")
        year, mon = int(m.group(1)), int(m.group(2))
        if not 1 <= mon <= 12:
            raise ValueError(f"Invalid month number in {month!r}")
        start = date(year, mon, 1)
        return cls(current_start=start, current_end=_add_months(start, 1), prior_start=_add_months(start, -1))

    @classmethod
    def previous_full_month(cls, today: date | None = None) -> "ReportPeriod":
        today = today or date.today()
        return cls.from_month(_add_months(date(today.year, today.month, 1), -1).strftime("%Y-%m"))

    def is_complete(self, today: date | None = None) -> bool:
        """True once the target month has ended (data may still be estimated)."""
        return (today or date.today()) >= self.current_end

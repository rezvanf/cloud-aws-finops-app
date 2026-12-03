"""Reconciliation checks. Any failure is surfaced in the report and fails the CLI run."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from .model import ZERO, CheckResult

if TYPE_CHECKING:
    from .config import ReportConfig
    from .model import OrgReport
    from .period import ReportPeriod

Nested = dict[str, dict[str, dict[date, Decimal]]]


def _sum(nested: dict[str, dict[date, Decimal]], d: date) -> Decimal:
    return sum((v.get(d, ZERO) for v in nested.values()), ZERO)


def run_checks(
    cfg: "ReportConfig", period: "ReportPeriod", report: "OrgReport", svc: Nested, rec: Nested
) -> list[CheckResult]:
    tol = cfg.reconciliation_tolerance
    adj_types = set(cfg.adjustment_record_types)
    checks: list[CheckResult] = []

    for label, d, pick in (
        (period.prior_label, period.prior_start, lambda c: c.prior),
        (period.label, period.current_start, lambda c: c.current),
    ):
        # 1. Accounts sum to the independent org total from Cost Explorer.
        expected = pick(report.metric_totals[cfg.metric])
        actual = pick(report.total)
        checks.append(
            CheckResult("Accounts sum to Cost Explorer org total", label, expected, actual, abs(actual - expected) <= tol)
        )

        # 2. Per account: service spend + adjustments = all-record-type total.
        bad: list[str] = []
        exp_sum = act_sum = ZERO
        for acct_id in set(svc) | set(rec):
            exp = _sum(rec.get(acct_id, {}), d)
            act = _sum(svc.get(acct_id, {}), d) + sum(
                (v.get(d, ZERO) for rt, v in rec.get(acct_id, {}).items() if rt in adj_types), ZERO
            )
            exp_sum += exp
            act_sum += act
            if abs(act - exp) > tol:
                bad.append(f"{acct_id} ({act - exp:+.2f})")
        checks.append(
            CheckResult(
                "Service spend + credits/refunds/tax = account totals",
                label,
                exp_sum,
                act_sum,
                not bad,
                "Mismatched accounts: " + ", ".join(sorted(bad)) if bad else "",
            )
        )

        # 3. Top-N + Other lines reconcile to each account's service spend.
        bad = []
        exp_sum = act_sum = ZERO
        for ar in report.accounts:
            exp = pick(ar.service_total)
            act = sum((pick(line.change) for line in ar.services), ZERO)
            exp_sum += exp
            act_sum += act
            if abs(act - exp) > tol:
                bad.append(ar.account.account_id)
        checks.append(
            CheckResult(
                f"Top {cfg.top_n} + Other = account service spend",
                label,
                exp_sum,
                act_sum,
                not bad,
                "Mismatched accounts: " + ", ".join(bad) if bad else "",
            )
        )
    return checks

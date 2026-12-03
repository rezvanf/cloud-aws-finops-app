"""Turns raw cost rows into the per-account and org-level report model."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .config import ReportConfig, Thresholds
from .model import (
    ZERO,
    Account,
    AccountReport,
    Change,
    CostData,
    CostRow,
    Driver,
    Flag,
    OrgReport,
    ServiceLine,
)
from .period import ReportPeriod
from .reconcile import run_checks

log = logging.getLogger(__name__)

UNATTRIBUTED = "Unattributed (no service)"
FORMER_MEMBER = "FORMER_MEMBER"
ADJUSTMENT_LABELS = {"Credit": "Credits", "Refund": "Refunds", "Tax": "Tax"}

# account -> key -> period -> amount
Nested = dict[str, dict[str, dict[date, Decimal]]]


def _service_name(raw: str) -> str:
    return UNATTRIBUTED if raw in ("", "NoService", "No service") else raw


def _nest(rows: list[CostRow], metric: str, rename=lambda k: k) -> Nested:
    out: Nested = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: ZERO)))
    for r in rows:
        acct, key = r.keys[0], rename(r.keys[1])
        out[acct][key][r.period_start] += r.amounts.get(metric, ZERO)
    return out


def classify(change: Change, t: Thresholds) -> Flag | None:
    """Flag a change only if it clears BOTH the % threshold and the absolute floor."""
    if abs(change.delta) < t.abs_floor:
        return None
    if change.prior == ZERO and change.current != ZERO:
        return Flag.NEW
    if change.current == ZERO and change.prior != ZERO:
        return Flag.STOPPED
    pct = change.pct
    if pct is None or abs(pct) < t.pct:
        return None
    return Flag.SPIKE if change.delta > 0 else Flag.DROP


def build_service_lines(
    services: dict[str, dict[date, Decimal]], top_n: int, period: ReportPeriod
) -> list[ServiceLine]:
    cur, pri = period.current_start, period.prior_start
    items = [
        (name, Change(prior=amts.get(pri, ZERO), current=amts.get(cur, ZERO)))
        for name, amts in services.items()
    ]
    items = [(n, c) for n, c in items if c.prior != ZERO or c.current != ZERO]
    items.sort(key=lambda nc: (-nc[1].current, -nc[1].prior, nc[0]))
    total_cur = sum((c.current for _, c in items), ZERO)

    def share(v: Decimal) -> Decimal | None:
        return (v / total_cur * Decimal("100")) if total_cur != ZERO else None

    lines = [ServiceLine(service=n, change=c, share=share(c.current)) for n, c in items[:top_n]]
    rest = items[top_n:]
    if rest:
        other = Change(
            prior=sum((c.prior for _, c in rest), ZERO),
            current=sum((c.current for _, c in rest), ZERO),
        )
        lines.append(
            ServiceLine(
                service=f"Other ({len(rest)} services)",
                change=other,
                share=share(other.current),
                is_other=True,
                rolled_up_count=len(rest),
            )
        )
    return lines


def find_drivers(
    total: Change, services: dict[str, dict[date, Decimal]], adjustments: dict[str, Change], period: ReportPeriod, n: int = 2
) -> list[Driver]:
    """The largest line-level movements in the same direction as the account's total change."""
    if total.delta == ZERO:
        return []
    cands = [
        Driver(name, amts.get(period.current_start, ZERO) - amts.get(period.prior_start, ZERO))
        for name, amts in services.items()
    ]
    for rt, c in adjustments.items():
        label = ADJUSTMENT_LABELS.get(rt, rt)
        if rt == "Credit":  # credits are negative: a positive delta means less credit was applied
            label = "Smaller credits" if c.delta > 0 else "Larger credits"
        cands.append(Driver(label, c.delta))
    same_dir = [d for d in cands if d.delta != ZERO and (d.delta > 0) == (total.delta > 0)]
    same_dir.sort(key=lambda d: -abs(d.delta))
    # Keep the main driver, plus others only if they explain at least 10% of the move.
    material = abs(total.delta) * Decimal("0.10")
    return [d for i, d in enumerate(same_dir[:n]) if i == 0 or abs(d.delta) >= material]


def build_report(
    cfg: ReportConfig, period: ReportPeriod, accounts: list[Account], payer_id: str, data: CostData
) -> OrgReport:
    m = cfg.metric
    cur, pri = period.current_start, period.prior_start
    svc = _nest(data.account_service, m, _service_name)
    rec = _nest(data.account_record_type, m)
    adj_types = set(cfg.adjustment_record_types)

    by_id = {a.account_id: a for a in accounts}
    cost_ids = set(svc) | set(rec)
    for acct_id in sorted(cost_ids - set(by_id)):
        # Spend from an account no longer in the Organization (left, or moved org).
        name = data.account_names.get(acct_id) or "(former member)"
        by_id[acct_id] = Account(account_id=acct_id, name=name, state=FORMER_MEMBER, is_payer=acct_id == payer_id)
        log.warning("spend from account outside organization", extra={"account_id": acct_id})

    reports: list[AccountReport] = []
    for acct_id, acct in by_id.items():
        acct_rec = rec.get(acct_id, {})
        acct_svc = svc.get(acct_id, {})
        total = Change(
            prior=sum((v.get(pri, ZERO) for v in acct_rec.values()), ZERO),
            current=sum((v.get(cur, ZERO) for v in acct_rec.values()), ZERO),
        )
        service_total = Change(
            prior=sum((v.get(pri, ZERO) for v in acct_svc.values()), ZERO),
            current=sum((v.get(cur, ZERO) for v in acct_svc.values()), ZERO),
        )
        adjustments = {
            rt: Change(prior=v.get(pri, ZERO), current=v.get(cur, ZERO))
            for rt, v in sorted(acct_rec.items())
            if rt in adj_types and (v.get(pri, ZERO) != ZERO or v.get(cur, ZERO) != ZERO)
        }
        reports.append(
            AccountReport(
                account=acct,
                total=total,
                service_total=service_total,
                services=build_service_lines(acct_svc, cfg.top_n, period),
                adjustments=adjustments,
                flag=classify(total, cfg.thresholds),
                drivers=find_drivers(total, acct_svc, adjustments, period),
            )
        )
    reports.sort(key=lambda r: (-r.total.current, -r.total.prior, r.account.account_id))

    # Org-level service view across all accounts.
    org_svc: dict[str, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for acct_svc in svc.values():
        for name, amts in acct_svc.items():
            for d, v in amts.items():
                org_svc[name][d] += v
    org_adj: dict[str, Change] = {}
    for rt in cfg.adjustment_record_types:
        p = sum((rec[a][rt].get(pri, ZERO) for a in rec if rt in rec[a]), ZERO)
        c = sum((rec[a][rt].get(cur, ZERO) for a in rec if rt in rec[a]), ZERO)
        if p != ZERO or c != ZERO:
            org_adj[rt] = Change(prior=p, current=c)

    metric_totals: dict[str, Change] = {}
    for metric in cfg.query_metrics:
        p = sum((r.amounts.get(metric, ZERO) for r in data.totals if r.period_start == pri), ZERO)
        c = sum((r.amounts.get(metric, ZERO) for r in data.totals if r.period_start == cur), ZERO)
        metric_totals[metric] = Change(prior=p, current=c)

    all_rows = data.account_service + data.account_record_type + data.totals
    provisional = any(r.estimated for r in all_rows if r.period_start == cur)

    org_total = Change(
        prior=sum((r.total.prior for r in reports), ZERO),
        current=sum((r.total.current for r in reports), ZERO),
    )
    report = OrgReport(
        month=period.key,
        month_label=period.label,
        prior_label=period.prior_label,
        metric=m,
        currency=cfg.currency,
        provisional=provisional,
        total=org_total,
        accounts=reports,
        top_services=build_service_lines(org_svc, cfg.top_n, period),
        adjustments=org_adj,
        metric_totals=metric_totals,
        checks=[],
        payer_account_id=payer_id,
    )
    report.checks = run_checks(cfg, period, report, svc, rec)
    log.info(
        "report built",
        extra={"accounts": len(reports), "flagged": len(report.flagged), "reconciled": report.reconciled},
    )
    return report

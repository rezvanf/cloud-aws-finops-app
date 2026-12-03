"""Plain-language headline bullets shared by the Markdown and HTML summaries."""

from __future__ import annotations

from collections import Counter

from ..config import METRIC_DEFINITIONS, ReportConfig
from ..model import AccountReport, OrgReport
from .fmt import money, pct


def top_movers(report: OrgReport, n: int) -> list[AccountReport]:
    movers = [a for a in report.accounts if a.total.delta != 0]
    movers.sort(key=lambda a: -abs(a.total.delta))
    return movers[:n]


def headline(report: OrgReport, cfg: ReportConfig) -> list[str]:
    c = report.currency
    t = report.total
    out = [
        f"Total {report.month_label} spend was {money(t.current, c)}, {money(t.delta, c, signed=True)} "
        f"({pct(t.pct)}) against {report.prior_label} ({money(t.prior, c)})."
    ]
    flagged = report.flagged
    counts = Counter(a.flag.value for a in flagged if a.flag)
    th = cfg.thresholds
    if flagged:
        detail = ", ".join(f"{v} {k.lower()}" for k, v in sorted(counts.items()))
        out.append(
            f"{len(flagged)} of {len(report.accounts)} accounts moved by at least ±{th.pct}% and "
            f"{money(th.abs_floor, c)} ({detail})."
        )
    else:
        out.append(f"No account moved by at least ±{th.pct}% and {money(th.abs_floor, c)}.")
    ups = [a for a in report.accounts if a.total.delta > 0]
    downs = [a for a in report.accounts if a.total.delta < 0]
    if ups:
        a = max(ups, key=lambda x: x.total.delta)
        out.append(f"Largest increase: {a.account.name} {money(a.total.delta, c, signed=True)}. {a.explain(c)}.")
    if downs:
        a = min(downs, key=lambda x: x.total.delta)
        out.append(f"Largest decrease: {a.account.name} {money(a.total.delta, c, signed=True)}. {a.explain(c)}.")
    if report.adjustments:
        parts = ", ".join(f"{rt.lower()} {money(ch.current, c)}" for rt, ch in report.adjustments.items())
        out.append(f"This month's total includes {parts}. They're shown separately from service spend.")
    out.append(
        "Data status: PROVISIONAL. Cost Explorer still marks this month as estimated, so rerun the report once the invoice is final."
        if report.provisional
        else "Data status: final. Cost Explorer no longer marks this month as estimated."
    )
    failed = [x for x in report.checks if not x.passed]
    out.append(
        f"Reconciliation: all {len(report.checks)} checks passed."
        if not failed
        else f"Reconciliation: {len(failed)} of {len(report.checks)} checks FAILED. Don't share these figures until the cause is found."
    )
    return out


def metric_note(report: OrgReport) -> str:
    return f"All figures use {report.metric}: {METRIC_DEFINITIONS.get(report.metric, '')}"

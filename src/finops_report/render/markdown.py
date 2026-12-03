"""Markdown executive summary."""

from __future__ import annotations

from ..config import METRIC_DEFINITIONS, ReportConfig
from ..model import Change, OrgReport
from .fmt import money, pct
from .narrative import headline, metric_note, top_movers


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"


def _table(headers: list[str], rows: list[list[str]], align: str) -> list[str]:
    seps = ["---:" if a == "r" else "---" for a in align]
    return [_row(headers), _row(seps)] + [_row(r) for r in rows] + [""]


def _chg(c: Change, cur: str) -> list[str]:
    return [money(c.prior, cur), money(c.current, cur), money(c.delta, cur, signed=True), pct(c.pct)]


def render_markdown(report: OrgReport, cfg: ReportConfig) -> str:
    c = report.currency
    status = "PROVISIONAL" if report.provisional else "Final"
    lines = [
        f"# AWS spend report: {report.month_label}",
        "",
        f"**Compared with:** {report.prior_label} · **Metric:** {report.metric} · **Currency:** {c} · **Data:** {status}",
        "",
        "## Summary",
        "",
    ]
    lines += [f"- {b}" for b in headline(report, cfg)] + [""]

    lines += ["## Biggest movers", ""]
    lines += _table(
        ["Account", "Prior", "Current", "Change", "%", "Flag", "Main drivers"],
        [[a.account.name, *_chg(a.total, c), a.flag.value if a.flag else "", a.explain(c)] for a in top_movers(report, cfg.top_movers)],
        "lrrrrll",
    )

    lines += [f"## Top {cfg.top_n} services (whole organization, before credits/refunds/tax)", ""]
    lines += _table(
        ["Service", "Prior", "Current", "Change", "%", "Share"],
        [[s.service, *_chg(s.change, c), pct(s.share, signed=False)] for s in report.top_services],
        "lrrrrr",
    )

    lines += ["## All accounts, month on month", ""]
    rows = []
    for a in report.accounts:
        tags = []
        if a.account.is_payer:
            tags.append("payer/shared")
        if a.account.state != "ACTIVE":
            tags.append(a.account.state.lower().replace("_", " "))
        name = a.account.name + (f" ({', '.join(tags)})" if tags else "")
        rows.append([a.account.account_id, name, *_chg(a.total, c), a.flag.value if a.flag else ""])
    lines += _table(["Account ID", "Name", "Prior", "Current", "Change", "%", "Flag"], rows, "llrrrrl")

    lines += ["## Top services by account", ""]
    for a in report.accounts:
        if a.total.prior == 0 and a.total.current == 0:
            continue
        lines += [f"### {a.account.name} ({a.account.account_id}): {money(a.total.current, c)}", ""]
        if a.explain(c):
            lines += [f"*{a.explain(c)}.*", ""]
        body = [[s.service, *_chg(s.change, c), pct(s.share, signed=False)] for s in a.services]
        body.append(["**Service spend subtotal**", *_chg(a.service_total, c), ""])
        for rt, ch in a.adjustments.items():
            body.append([f"{rt} (adjustment)", *_chg(ch, c), ""])
        body.append(["**Account total**", *_chg(a.total, c), ""])
        lines += _table(["Service", "Prior", "Current", "Change", "%", "Share"], body, "lrrrrr")

    lines += ["## Appendix: cost definitions and reconciliation", "", metric_note(report), ""]
    lines += _table(
        ["Metric", "Prior", "Current", "Change", "%", "Definition"],
        [[m, *_chg(ch, c), METRIC_DEFINITIONS.get(m, "")] for m, ch in report.metric_totals.items()],
        "lrrrrl",
    )
    lines += _table(
        ["Check", "Period", "Expected", "Actual", "Result"],
        [[x.name, x.period, money(x.expected, c, decimals=2), money(x.actual, c, decimals=2), "PASS" if x.passed else f"FAIL {x.detail}"] for x in report.checks],
        "llrrl",
    )
    lines += [
        "Notes: credits, refunds and tax are shown as separate adjustment lines and excluded from service rankings. "
        "Accounts that are suspended, closed or have left the Organization are still listed if they had spend in either month. "
        "Payer-account charges (support, tax, unused commitments) are shown as shared costs, not allocated to other accounts.",
        "",
    ]
    return "\n".join(lines)

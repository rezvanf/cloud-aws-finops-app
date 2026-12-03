"""Self-contained, print-friendly HTML executive summary (no external assets)."""

from __future__ import annotations

from html import escape

from ..config import METRIC_DEFINITIONS, ReportConfig
from ..model import Change, OrgReport, ServiceLine
from .fmt import money, pct
from .narrative import headline, metric_note, top_movers

CSS = """
:root{--ink:#1d2433;--muted:#5b6475;--line:#e3e6ec;--bg:#fff;--up:#b42318;--down:#067647;--accent:#2e5aac;--warn:#b54708}
*{box-sizing:border-box}body{font:14px/1.5 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg);margin:0;padding:32px;max-width:1100px;margin:auto}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 8px;border-bottom:1px solid var(--line);padding-bottom:6px}h3{font-size:15px;margin:22px 0 4px}
.meta{color:var(--muted);margin-bottom:20px}.badge{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600}
.final{background:#ecfdf3;color:var(--down)}.prov{background:#fffaeb;color:var(--warn)}.fail{background:#fef3f2;color:var(--up)}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0}.tile{border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.tile .k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}.tile .v{font-size:22px;font-weight:650;font-variant-numeric:tabular-nums}
ul.summary li{margin:4px 0}table{border-collapse:collapse;width:100%;margin:8px 0 4px;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{font-size:12px;color:var(--muted);font-weight:600}
td.n,th.n{text-align:right;white-space:nowrap}.up{color:var(--up)}.down{color:var(--down)}tr.sub td{font-weight:600;background:#f8f9fb}tr.total td{font-weight:700;border-top:2px solid var(--ink)}
tr.adj td{color:var(--muted)}.flag{font-size:11px;font-weight:700;padding:1px 6px;border-radius:4px;background:#f2f4f7}
.flag.SPIKE,.flag.NEW{background:#fef3f2;color:var(--up)}.flag.DROP,.flag.STOPPED{background:#ecfdf3;color:var(--down)}
.bar{display:inline-block;height:8px;background:var(--accent);border-radius:2px;vertical-align:middle;margin-right:6px}.note{color:var(--muted);font-size:12px}
.why{color:var(--muted);font-size:12px}@media print{body{padding:0}h2{break-after:avoid}table{break-inside:auto}tr{break-inside:avoid}}
@media (max-width:700px){.tiles{grid-template-columns:repeat(2,1fr)}body{padding:14px}}
"""


def _cls(v) -> str:  # increases in cost shown red, decreases green
    return "up" if v > 0 else "down" if v < 0 else ""


def _chg_cells(c: Change, cur: str) -> str:
    return (
        f'<td class="n">{money(c.prior, cur)}</td><td class="n">{money(c.current, cur)}</td>'
        f'<td class="n {_cls(c.delta)}">{money(c.delta, cur, signed=True)}</td>'
        f'<td class="n {_cls(c.delta)}">{pct(c.pct)}</td>'
    )


def _flag(f) -> str:
    return f'<span class="flag {f.value}">{f.value}</span>' if f else ""


def _svc_rows(lines: list[ServiceLine], cur: str) -> str:
    out = []
    for s in lines:
        width = int(float(s.share or 0) * 0.8)
        share = f'<span class="bar" style="width:{max(width, 0)}px"></span>{pct(s.share, signed=False)}' if s.share is not None else "n/a"
        out.append(f"<tr><td>{escape(s.service)}</td>{_chg_cells(s.change, cur)}<td class=\"n\">{share}</td></tr>")
    return "".join(out)


HEAD = '<tr><th>{0}</th><th class="n">Prior</th><th class="n">Current</th><th class="n">Change</th><th class="n">%</th>{1}</tr>'


def render_html(report: OrgReport, cfg: ReportConfig) -> str:
    c = report.currency
    t = report.total
    status = '<span class="badge prov">PROVISIONAL</span>' if report.provisional else '<span class="badge final">Final</span>'
    recon = (
        '<span class="badge final">Reconciled</span>'
        if report.reconciled
        else '<span class="badge fail">Reconciliation FAILED</span>'
    )
    p: list[str] = [
        f"<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>AWS spend report: {escape(report.month_label)}</title><style>{CSS}</style></head><body>",
        f"<h1>AWS spend report: {escape(report.month_label)}</h1>",
        f'<div class="meta">Compared with {escape(report.prior_label)} · {escape(report.metric)} · {c} · {status} {recon}</div>',
        '<div class="tiles">',
        f'<div class="tile"><div class="k">{escape(report.month_label)} spend</div><div class="v">{money(t.current, c)}</div></div>',
        f'<div class="tile"><div class="k">Change vs prior</div><div class="v {_cls(t.delta)}">{money(t.delta, c, signed=True)}</div></div>',
        f'<div class="tile"><div class="k">% change</div><div class="v {_cls(t.delta)}">{pct(t.pct)}</div></div>',
        f'<div class="tile"><div class="k">Flagged accounts</div><div class="v">{len(report.flagged)} / {len(report.accounts)}</div></div>',
        "</div>",
        '<h2>Summary</h2><ul class="summary">',
        *[f"<li>{escape(b)}</li>" for b in headline(report, cfg)],
        "</ul>",
        "<h2>Biggest movers</h2><table>",
        HEAD.format("Account", "<th>Flag</th><th>Main drivers</th>"),
    ]
    for a in top_movers(report, cfg.top_movers):
        p.append(f"<tr><td>{escape(a.account.name)}</td>{_chg_cells(a.total, c)}<td>{_flag(a.flag)}</td><td class=\"why\">{escape(a.explain(c))}</td></tr>")
    p.append("</table>")

    p += [f"<h2>Top {cfg.top_n} services (whole organization)</h2><p class=\"note\">Before credits, refunds and tax.</p><table>", HEAD.format("Service", '<th class="n">Share</th>'), _svc_rows(report.top_services, c), "</table>"]

    p += ["<h2>All accounts, month on month</h2><table>", HEAD.format("Account", "<th>Flag</th>")]
    for a in report.accounts:
        tags = []
        if a.account.is_payer:
            tags.append("payer / shared")
        if a.account.state != "ACTIVE":
            tags.append(a.account.state.lower().replace("_", " "))
        tag = f' <span class="note">({escape(", ".join(tags))})</span>' if tags else ""
        p.append(f"<tr><td>{escape(a.account.name)}<br><span class=\"note\">{a.account.account_id}</span>{tag}</td>{_chg_cells(a.total, c)}<td>{_flag(a.flag)}</td></tr>")
    p += [f'<tr class="total"><td>Organization total</td>{_chg_cells(t, c)}<td></td></tr>', "</table>"]

    p.append("<h2>Top services by account</h2>")
    for a in report.accounts:
        if a.total.prior == 0 and a.total.current == 0:
            continue
        p.append(f"<h3>{escape(a.account.name)} <span class=\"note\">{a.account.account_id}</span> {_flag(a.flag)}</h3>")
        if a.explain(c):
            p.append(f'<div class="why">{escape(a.explain(c))}.</div>')
        p += ["<table>", HEAD.format("Service", '<th class="n">Share</th>'), _svc_rows(a.services, c)]
        p.append(f'<tr class="sub"><td>Service spend subtotal</td>{_chg_cells(a.service_total, c)}<td></td></tr>')
        for rt, ch in a.adjustments.items():
            p.append(f'<tr class="adj"><td>{escape(rt)} (adjustment)</td>{_chg_cells(ch, c)}<td></td></tr>')
        p += [f'<tr class="total"><td>Account total</td>{_chg_cells(a.total, c)}<td></td></tr>', "</table>"]

    p += ["<h2>Appendix: cost definitions and reconciliation</h2>", f'<p class="note">{escape(metric_note(report))}</p><table>', HEAD.format("Metric", "<th>Definition</th>")]
    for m, ch in report.metric_totals.items():
        p.append(f"<tr><td>{escape(m)}</td>{_chg_cells(ch, c)}<td class=\"note\">{escape(METRIC_DEFINITIONS.get(m, ''))}</td></tr>")
    p += ["</table><table>", '<tr><th>Check</th><th>Period</th><th class="n">Expected</th><th class="n">Actual</th><th>Result</th></tr>']
    for x in report.checks:
        res = '<span class="badge final">PASS</span>' if x.passed else f'<span class="badge fail">FAIL</span> {escape(x.detail)}'
        p.append(f"<tr><td>{escape(x.name)}</td><td>{escape(x.period)}</td><td class=\"n\">{money(x.expected, c, decimals=2)}</td><td class=\"n\">{money(x.actual, c, decimals=2)}</td><td>{res}</td></tr>")
    p += [
        "</table>",
        '<p class="note">Credits, refunds and tax are shown as separate adjustment lines and excluded from service rankings. '
        "Accounts that are suspended, closed or have left the Organization are still listed if they had spend in either month. "
        "Payer-account charges (support, tax, unused commitments) are shown as shared costs, not allocated to other accounts.</p>",
        "</body></html>",
    ]
    return "\n".join(p)

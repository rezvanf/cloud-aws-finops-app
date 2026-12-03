"""Structured outputs: CSV tables (slide/spreadsheet-ready) and a full JSON model."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ..model import Change, OrgReport
from .fmt import dec


def _change_cols(c: Change) -> dict[str, str]:
    return {"prior": dec(c.prior), "current": dec(c.current), "delta": dec(c.delta), "pct_change": dec(c.pct, 1)}


def _write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def write_tables(report: OrgReport, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    rows = []
    for a in report.accounts:
        rows.append(
            {
                "account_id": a.account.account_id,
                "account_name": a.account.name,
                "state": a.account.state,
                "is_payer": a.account.is_payer,
                **_change_cols(a.total),
                "flag": a.flag.value if a.flag else "",
                "explanation": a.explain(report.currency),
            }
        )
    p = out / "account_mom.csv"
    _write_csv(p, rows, ["account_id", "account_name", "state", "is_payer", "prior", "current", "delta", "pct_change", "flag", "explanation"])
    paths.append(p)

    rows = []
    for a in report.accounts:
        for rank, line in enumerate(a.services, start=1):
            rows.append(
                {
                    "account_id": a.account.account_id,
                    "account_name": a.account.name,
                    "rank": "" if line.is_other else rank,
                    "service": line.service,
                    **_change_cols(line.change),
                    "share_of_account_pct": dec(line.share, 1),
                }
            )
    p = out / "account_top_services.csv"
    _write_csv(p, rows, ["account_id", "account_name", "rank", "service", "prior", "current", "delta", "pct_change", "share_of_account_pct"])
    paths.append(p)

    rows = []
    for a in report.accounts:
        for rt, c in a.adjustments.items():
            rows.append({"account_id": a.account.account_id, "account_name": a.account.name, "record_type": rt, **_change_cols(c)})
    p = out / "adjustments.csv"
    _write_csv(p, rows, ["account_id", "account_name", "record_type", "prior", "current", "delta", "pct_change"])
    paths.append(p)

    rows = [
        {"check": c.name, "period": c.period, "expected": dec(c.expected), "actual": dec(c.actual), "difference": dec(c.difference), "passed": c.passed, "detail": c.detail}
        for c in report.checks
    ]
    p = out / "reconciliation.csv"
    _write_csv(p, rows, ["check", "period", "expected", "actual", "difference", "passed", "detail"])
    paths.append(p)

    p = out / "report.json"
    p.write_text(json.dumps(to_dict(report), indent=2), encoding="utf-8")
    paths.append(p)
    return paths


def to_dict(report: OrgReport) -> dict[str, Any]:
    return {
        "month": report.month,
        "metric": report.metric,
        "currency": report.currency,
        "provisional": report.provisional,
        "reconciled": report.reconciled,
        "payer_account_id": report.payer_account_id,
        "total": _change_cols(report.total),
        "metric_totals": {k: _change_cols(v) for k, v in report.metric_totals.items()},
        "adjustments": {k: _change_cols(v) for k, v in report.adjustments.items()},
        "top_services": [{"service": s.service, **_change_cols(s.change), "share_pct": dec(s.share, 1)} for s in report.top_services],
        "accounts": [
            {
                "account_id": a.account.account_id,
                "account_name": a.account.name,
                "state": a.account.state,
                "is_payer": a.account.is_payer,
                "total": _change_cols(a.total),
                "service_total": _change_cols(a.service_total),
                "flag": a.flag.value if a.flag else None,
                "explanation": a.explain(report.currency),
                "services": [{"service": s.service, **_change_cols(s.change), "share_pct": dec(s.share, 1), "is_other": s.is_other} for s in a.services],
                "adjustments": {k: _change_cols(v) for k, v in a.adjustments.items()},
            }
            for a in report.accounts
        ],
        "checks": [
            {"name": c.name, "period": c.period, "expected": dec(c.expected), "actual": dec(c.actual), "passed": c.passed, "detail": c.detail}
            for c in report.checks
        ],
    }

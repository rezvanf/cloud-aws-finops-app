"""Command-line entry point.

    finops-report run --month 2026-11 [--role-arn ARN | --profile NAME] [--out reports]
    finops-report run --month 2026-11 --fixtures tests/fixtures/sample      # offline
    finops-report run --month 2026-11 --dry-run                             # show planned calls only
    finops-report preflight [--role-arn ARN | --profile NAME]               # check permissions
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .analysis import build_report
from .config import ReportConfig
from .logging_setup import configure
from .period import ReportPeriod
from .render.html import render_html
from .render.markdown import render_markdown
from .render.tabular import write_tables
from .sources.cost_explorer import CostExplorerSource, build_requests
from .sources.fixtures import FixtureCEClient, FixtureOrgClient, RecordingCEClient, RecordingOrgClient
from .sources.organizations import OrganizationsSource

log = logging.getLogger("finops_report")

CE_COST_PER_REQUEST_USD = 0.01

EXIT_OK, EXIT_ERROR, EXIT_UNRECONCILED = 0, 1, 2


def _add_auth(p: argparse.ArgumentParser) -> None:
    p.add_argument("--profile", help="AWS named profile (e.g. an SSO profile for the payer account)")
    p.add_argument("--role-arn", help="Existing read-only billing role to assume in the payer account")
    p.add_argument("--external-id", help="External ID for the role trust policy, if required")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="finops-report", description="Monthly AWS Organization FinOps report")
    ap.add_argument("--log-level", default="INFO")
    ap.add_argument("--plain-logs", action="store_true", help="Human-readable logs instead of JSON lines")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Build the report for a billing month")
    run.add_argument("--month", help="Target month YYYY-MM (default: last full month)")
    run.add_argument("--config", type=Path, help="TOML config file (see finops.example.toml)")
    run.add_argument("--out", type=Path, default=Path("reports"), help="Output root (default ./reports)")
    run.add_argument("--fixtures", type=Path, help="Run offline from recorded API responses in this directory")
    run.add_argument("--dry-run", action="store_true", help="Print planned API requests and cost; call nothing")
    run.add_argument("--no-raw", action="store_true", help="Don't save raw API responses alongside the report")
    run.add_argument("--allow-incomplete-month", action="store_true", help="Allow reporting on a month not yet ended")
    _add_auth(run)

    pre = sub.add_parser("preflight", help="Check credentials and permissions (costs one $0.01 CE request)")
    _add_auth(pre)
    return ap.parse_args(argv)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_run(args: argparse.Namespace, today: date | None = None) -> int:
    cfg = ReportConfig.from_toml(args.config) if args.config else ReportConfig()
    period = ReportPeriod.from_month(args.month) if args.month else ReportPeriod.previous_full_month(today)
    if not period.is_complete(today) and not args.allow_incomplete_month:
        log.error("target month has not ended", extra={"month": period.key})
        return EXIT_ERROR

    if args.dry_run:
        reqs = build_requests(period, cfg.query_metrics, list(cfg.adjustment_record_types))
        print(json.dumps({"month": period.key, "requests": reqs}, indent=2))
        print(
            f"\n{len(reqs)} Cost Explorer queries (each page is billed at ${CE_COST_PER_REQUEST_USD:.2f}); "
            "plus Organizations ListAccounts/DescribeOrganization (no charge).",
            file=sys.stderr,
        )
        return EXIT_OK

    out_dir = args.out / period.key
    raw_dir = out_dir / "raw"
    caller = ""
    if args.fixtures:
        ce_client: Any = FixtureCEClient(args.fixtures)
        org_client: Any = FixtureOrgClient(args.fixtures)
        source = f"fixtures:{args.fixtures}"
    else:
        from .aws import make_client, make_session  # noqa: PLC0415  (boto3 only needed for live runs)

        session = make_session(args.profile, args.role_arn, args.external_id)
        caller = session.client("sts", region_name="us-east-1").get_caller_identity()["Arn"]
        ce_client, org_client = make_client(session, "ce"), make_client(session, "organizations")
        if not args.no_raw:
            ce_client, org_client = RecordingCEClient(ce_client, raw_dir), RecordingOrgClient(org_client, raw_dir)
        source = "cost-explorer"
    log.info("run started", extra={"month": period.key, "source": source, "caller": caller, "metric": cfg.metric})

    orgs = OrganizationsSource(org_client)
    accounts = orgs.list_accounts()
    payer = orgs.payer_account_id()
    data = CostExplorerSource(ce_client).fetch(period, cfg.query_metrics, list(cfg.adjustment_record_types))
    report = build_report(cfg, period, accounts, payer, data)

    out_dir.mkdir(parents=True, exist_ok=True)
    files = [out_dir / "summary.md", out_dir / "summary.html"]
    files[0].write_text(render_markdown(report, cfg), encoding="utf-8")
    files[1].write_text(render_html(report, cfg), encoding="utf-8")
    files += write_tables(report, out_dir)

    meta = {
        "tool_version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "month": period.key,
        "prior_month": period.prior_start.strftime("%Y-%m"),
        "metric": cfg.metric,
        "currency": cfg.currency,
        "thresholds": {"pct": str(cfg.thresholds.pct), "abs_floor": str(cfg.thresholds.abs_floor)},
        "source": source,
        "caller_arn": caller,
        "ce_api_requests": data.api_calls,
        "ce_estimated_cost_usd": round(data.api_calls * CE_COST_PER_REQUEST_USD, 2) if not args.fixtures else 0,
        "provisional": report.provisional,
        "reconciled": report.reconciled,
        "files": {f.name: _sha256(f) for f in files},
    }
    (out_dir / "run_metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    log.info("run finished", extra={"out": str(out_dir), "reconciled": report.reconciled, "provisional": report.provisional})
    print(str(out_dir))
    if not report.reconciled:
        log.error("reconciliation failed: see reconciliation.csv before sharing")
        return EXIT_UNRECONCILED
    return EXIT_OK


def cmd_preflight(args: argparse.Namespace) -> int:
    from .aws import make_client, make_session  # noqa: PLC0415

    results: list[tuple[str, bool, str]] = []
    try:
        session = make_session(args.profile, args.role_arn, args.external_id)
        arn = session.client("sts", region_name="us-east-1").get_caller_identity()["Arn"]
        results.append(("sts:GetCallerIdentity / AssumeRole", True, arn))
    except Exception as exc:  # noqa: BLE001
        results.append(("sts:GetCallerIdentity / AssumeRole", False, str(exc)))
        session = None
    if session is not None:
        org = make_client(session, "organizations")
        ce = make_client(session, "ce")
        probes = [
            ("organizations:DescribeOrganization", lambda: org.describe_organization()["Organization"]["MasterAccountId"]),
            ("organizations:ListAccounts", lambda: f"{len(org.list_accounts(MaxResults=1)['Accounts'])} account returned"),
            (
                "ce:GetCostAndUsage",
                lambda: ce.get_cost_and_usage(
                    TimePeriod={"Start": ReportPeriod.previous_full_month().current_start.isoformat(),
                                "End": ReportPeriod.previous_full_month().current_end.isoformat()},
                    Granularity="MONTHLY", Metrics=["NetAmortizedCost"],
                )["ResultsByTime"][0]["Total"]["NetAmortizedCost"]["Unit"],
            ),
        ]
        for name, fn in probes:
            try:
                results.append((name, True, str(fn())))
            except Exception as exc:  # noqa: BLE001
                results.append((name, False, str(exc)))
    for name, ok, detail in results:
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {detail}")
    return EXIT_OK if all(ok for _, ok, _ in results) else EXIT_ERROR


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure(args.log_level, json_logs=not args.plain_logs)
    try:
        if args.command == "run":
            return cmd_run(args)
        return cmd_preflight(args)
    except Exception:  # noqa: BLE001
        log.exception("run failed")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())

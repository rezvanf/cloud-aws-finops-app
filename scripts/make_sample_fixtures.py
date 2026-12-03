"""Generate a synthetic, internally consistent fixture set (October -> November 2026).

Scenario covers: payer/shared costs and tax, a production EC2 spike, an expiring credit,
a refund, a suspended account, a closed account with no spend, a newly joined account,
spend from an account that has left the Organization, >10 services (forces an "Other"
line), and paginated responses whose groups for one month span two pages.

    python scripts/make_sample_fixtures.py tests/fixtures/sample
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

OCT, NOV = "2026-10-01", "2026-11-01"
END = {OCT: NOV, NOV: "2026-12-01"}
EDP = Decimal("0.94")  # 6% negotiated discount applied to usage in Net* metrics
EC2 = "Amazon Elastic Compute Cloud - Compute"

ACCOUNTS = [
    ("111111111111", "org-management", "ACTIVE", "2019-03-01"),
    ("222222222222", "prod-wealth-platform", "ACTIVE", "2019-04-12"),
    ("333333333333", "dev-sandbox", "ACTIVE", "2020-01-20"),
    ("444444444444", "data-analytics", "ACTIVE", "2021-06-02"),
    ("555555555555", "legacy-crm", "SUSPENDED", "2019-05-05"),
    ("666666666666", "new-ai-lab", "ACTIVE", "2026-11-04"),
    ("888888888888", "security-tooling", "ACTIVE", "2019-03-02"),
    ("999999999999", "closed-poc", "CLOSED", "2022-02-14"),
]
FORMER = ("777777777777", "old-marketing-site")

# (account, service, record_type, oct, nov) amortized amounts
LINES = [
    ("111111111111", "AWS Support (Business)", "Usage", 4200, 4650),
    ("111111111111", "AWS CloudTrail", "Usage", 310, 320),
    ("111111111111", "AWS Cost Explorer", "Usage", 12, 14),
    ("111111111111", "Tax", "Tax", 850, 990),
    ("222222222222", EC2, "Usage", 38000, 52000),
    ("222222222222", "Amazon Relational Database Service", "Usage", 15200, 15600),
    ("222222222222", "Amazon Simple Storage Service", "Usage", 6100, 6300),
    ("222222222222", "AmazonCloudWatch", "Usage", 2100, 2900),
    ("222222222222", "Amazon Virtual Private Cloud", "Usage", 1300, 1450),
    ("222222222222", "Elastic Load Balancing", "Usage", 1800, 1850),
    ("222222222222", "Amazon DynamoDB", "Usage", 950, 990),
    ("222222222222", "Amazon GuardDuty", "Usage", 640, 700),
    ("222222222222", "AWS Lambda", "Usage", 420, 460),
    ("222222222222", "AWS Config", "Usage", 380, 390),
    ("222222222222", "AWS WAF", "Usage", 330, 340),
    ("222222222222", "AWS Key Management Service", "Usage", 210, 215),
    ("222222222222", "AWS Secrets Manager", "Usage", 90, 95),
    ("222222222222", "Amazon Route 53", "Usage", 60, 60),
    ("333333333333", EC2, "Usage", 5200, 5400),
    ("333333333333", "Amazon Simple Storage Service", "Usage", 300, 320),
    ("333333333333", EC2, "Credit", -2500, -500),
    ("444444444444", "Amazon Redshift", "Usage", 9800, 5100),
    ("444444444444", "AWS Glue", "Usage", 1500, 1200),
    ("444444444444", "Amazon Simple Storage Service", "Usage", 2200, 2250),
    ("444444444444", "Amazon Athena", "Usage", 700, 650),
    ("444444444444", "Amazon Redshift", "Refund", 0, -400),
    ("555555555555", EC2, "Usage", 1400, 0),
    ("555555555555", "Amazon Simple Storage Service", "Usage", 30, 30),
    ("666666666666", "Amazon Bedrock", "Usage", 0, 3800),
    ("666666666666", "Amazon SageMaker", "Usage", 0, 1200),
    ("777777777777", "Amazon CloudFront", "Usage", 220, 180),
    ("777777777777", "Amazon Simple Storage Service", "Usage", 40, 40),
    ("888888888888", "Amazon GuardDuty", "Usage", 900, 930),
    ("888888888888", "AWS Security Hub", "Usage", 400, 410),
    ("888888888888", "Amazon Detective", "Usage", 150, 155),
]


def _cents(*parts: str) -> Decimal:
    """Deterministic fractional noise so numbers look like real billing data."""
    h = int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:6], 16)
    return Decimal(h % 100) / Decimal(100)


def metrics_for(acct: str, svc: str, rt: str, base: int, month: str) -> dict[str, Decimal]:
    if base == 0:
        return {"NetAmortizedCost": Decimal(0), "AmortizedCost": Decimal(0), "UnblendedCost": Decimal(0)}
    amort = Decimal(base) + (_cents(acct, svc, rt, month) if rt == "Usage" else Decimal(0))
    net = amort * EDP if rt == "Usage" else amort
    unblended = amort * Decimal("0.85") if svc == EC2 and rt == "Usage" else amort
    q = Decimal("0.0000000001")
    return {"NetAmortizedCost": net.quantize(q), "AmortizedCost": amort.quantize(q), "UnblendedCost": unblended.quantize(q)}


def fmt(m: dict[str, Decimal]) -> dict[str, dict[str, str]]:
    return {k: {"Amount": str(v), "Unit": "USD"} for k, v in m.items()}


def add(a: dict[str, Decimal], b: dict[str, Decimal]) -> dict[str, Decimal]:
    return {k: a.get(k, Decimal(0)) + b.get(k, Decimal(0)) for k in set(a) | set(b)}


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.json"):
        f.unlink()
    names = {a[0]: a[1] for a in ACCOUNTS} | {FORMER[0]: FORMER[1]}
    attrs = [{"Value": k, "Attributes": {"description": v}} for k, v in sorted(names.items())]

    svc: dict[str, dict[tuple[str, str], dict[str, Decimal]]] = {OCT: defaultdict(dict), NOV: defaultdict(dict)}
    rec: dict[str, dict[tuple[str, str], dict[str, Decimal]]] = {OCT: defaultdict(dict), NOV: defaultdict(dict)}
    tot: dict[str, dict[str, Decimal]] = {OCT: {}, NOV: {}}
    for acct, service, rt, o, n in LINES:
        for month, base in ((OCT, o), (NOV, n)):
            if base == 0:
                continue
            m = metrics_for(acct, service, rt, base, month)
            if rt not in ("Credit", "Refund", "Tax"):
                svc[month][(acct, service)] = add(svc[month][(acct, service)], m)
            rec[month][(acct, rt)] = add(rec[month][(acct, rt)], m)
            tot[month] = add(tot[month], m)

    def results(data, split_at: int | None = None):
        oct_groups = [{"Keys": list(k), "Metrics": fmt(v)} for k, v in sorted(data[OCT].items())]
        nov_groups = [{"Keys": list(k), "Metrics": fmt(v)} for k, v in sorted(data[NOV].items())]

        def block(month, groups):
            return {"TimePeriod": {"Start": month, "End": END[month]}, "Total": {}, "Groups": groups, "Estimated": False}

        if split_at is None:
            return [{"GroupDefinitions": [], "ResultsByTime": [block(OCT, oct_groups), block(NOV, nov_groups)], "DimensionValueAttributes": attrs}]
        # Page 1: all of October + first part of November. Page 2: rest of November.
        return [
            {"ResultsByTime": [block(OCT, oct_groups), block(NOV, nov_groups[:split_at])], "DimensionValueAttributes": attrs},
            {"ResultsByTime": [block(NOV, nov_groups[split_at:])], "DimensionValueAttributes": attrs},
        ]

    pages = {
        "account_service": results(svc, split_at=12),
        "account_record_type": results(rec),
        "total": [{"ResultsByTime": [
            {"TimePeriod": {"Start": mth, "End": END[mth]}, "Total": fmt(tot[mth]), "Groups": [], "Estimated": False}
            for mth in (OCT, NOV)
        ]}],
    }
    for key, pgs in pages.items():
        for i, p in enumerate(pgs, start=1):
            (out / f"ce_{key}_page{i}.json").write_text(json.dumps(p, indent=2))

    org_accounts = [
        {"Id": i, "Arn": f"arn:aws:organizations::111111111111:account/o-example/{i}", "Email": f"aws+{n}@example.com",
         "Name": n, "Status": "SUSPENDED" if s != "ACTIVE" else "ACTIVE", "State": s, "JoinedMethod": "CREATED",
         "JoinedTimestamp": f"{j}T09:00:00+00:00"}
        for i, n, s, j in ACCOUNTS
    ]
    (out / "org_accounts.json").write_text(json.dumps([{"Accounts": org_accounts[:5]}, {"Accounts": org_accounts[5:]}], indent=2))
    (out / "org_describe.json").write_text(json.dumps({"Organization": {"Id": "o-example", "MasterAccountId": "111111111111", "FeatureSet": "ALL"}}, indent=2))
    print(f"wrote fixtures to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "tests/fixtures/sample"))

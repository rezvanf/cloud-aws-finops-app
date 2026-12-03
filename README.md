# finops-report

[![CI](https://github.com/rezvanf/cloud-aws-finops-app/actions/workflows/ci.yml/badge.svg)](https://github.com/rezvanf/cloud-aws-finops-app/actions/workflows/ci.yml)

A monthly AWS Organization cost report for the CTO and Finance leads. Run it from the payer (management) account. For the target month and the month before, it produces:

- **Per-account month-on-month figures** for every account in the Organization, including suspended and closed accounts, plus any spend from accounts that have left. Each row has prior, current, absolute and % change, and a flag (`SPIKE`, `DROP`, `NEW`, `STOPPED`) with a one-line explanation of what drove the change.
- **Top 10 services per account**, with each service's share of the account and its MoM change. All other services roll up into an `Other (n services)` line, so the account totals reconcile exactly.
- **A leadership pack**: `summary.html` (self-contained and print-friendly), `summary.md`, CSV tables ready for slides or spreadsheets, `report.json`, and `run_metadata.json`. The metadata records SHA-256 hashes of each output for audit.
- **Reconciliation checks**: accounts sum to the Cost Explorer org total, service spend + credits/refunds/tax = account totals, and top 10 + Other = account service spend. If any check fails, the CLI exits with code `2` and the report says FAILED.

## Data source and cost

v1 uses the Cost Explorer API (`ce:GetCostAndUsage`). Each run makes 3 queries, each covering both months with MONTHLY granularity:

| Query | GroupBy | Purpose |
|---|---|---|
| `account_service` | LINKED_ACCOUNT, SERVICE (filtered to exclude Credit/Refund/Tax) | Service rankings |
| `account_record_type` | LINKED_ACCOUNT, RECORD_TYPE | Account totals, credits, refunds, tax |
| `total` | none | Independent org total used to reconcile |

Every metric (the headline plus the appendix metrics) comes back in the same calls. A typical org needs 3–30 paged requests, at $0.01 per request. Organizations calls are free. The tool reads data through a `CostSource` interface (`sources/base.py`), so a CUR 2.0 / Athena source can be added later without changing the analysis or the renderers.

## Cost definitions

| Metric | Meaning | Use |
|---|---|---|
| **NetAmortizedCost** (default headline) | RI/SP fees spread across the usage they cover, after EDP/private-pricing discounts | True run cost; best for MoM trends |
| AmortizedCost | Same, before negotiated discounts | |
| UnblendedCost | Charges as incurred; upfront fees land in the purchase month | Closest to the invoice |

The appendix shows the org total under all three metrics, so Finance can see how the headline figure relates to the invoice.

**Treatment of adjustments.** Credits, refunds and tax are excluded from service rankings and shown as separate lines beneath each account's service subtotal. Without this, a credit expiring would look like a usage spike. You can change the list with `adjustment_record_types`. If you switch the headline to `UnblendedCost`, run `aws ce get-dimension-values --dimension RECORD_TYPE ...` first and consider adding the discount record types (e.g. EDP discount) to that list.

**Shared costs.** Charges billed to the payer account (Support, tax, unused commitments) are labelled `payer / shared`. They are not allocated to other accounts. Allocation via Cost Categories is a natural v2 feature.

**Provisional data.** If Cost Explorer still marks the target month as `Estimated`, usually in the first few days after month end, the report is marked PROVISIONAL. Rerun it after the invoice is finalised.

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

### Credentials: use your existing role

The tool assumes your existing role in the payer account. It never creates one.

```bash
# Check the role has everything the report needs (makes one $0.01 Cost Explorer request)
finops-report preflight --profile payer-sso --role-arn arn:aws:iam::<payer-id>:role/<your-billing-read-role>
```

The required permissions are `ce:GetCostAndUsage`, `ce:GetDimensionValues`, `organizations:DescribeOrganization` and `organizations:ListAccounts`, as listed in `iam/required-permissions.json`. If preflight shows a gap, `iam/attach_to_existing_role.tf` attaches exactly that policy to your existing role:

```bash
cd iam && terraform init && terraform apply -var role_name=<your-billing-read-role>
```

You can omit `--role-arn` if your profile already has the permissions. `--external-id` is available if your role's trust policy requires one.

## Running the report

```bash
# Last full month (default)
finops-report run --profile payer-sso --role-arn arn:aws:iam::<payer-id>:role/<role>

# A specific month, with your config
finops-report run --month 2026-11 --config finops.toml --profile payer-sso --role-arn <arn>

# See the exact API requests and cost without calling AWS
finops-report run --month 2026-11 --dry-run

# Offline from the bundled synthetic fixtures (no AWS access needed)
finops-report run --month 2026-11 --fixtures tests/fixtures/sample --out /tmp/reports
```

Outputs go to `reports/<YYYY-MM>/`. Live runs also save the raw API responses in `reports/<YYYY-MM>/raw/`. That gives you audit evidence, and the folder can be replayed with `--fixtures reports/2026-11/raw` to regenerate the report or debug it without calling AWS again. Use `--no-raw` to skip saving them.

**Treat `reports/` as confidential.** It contains account names and spend figures. Keep it out of git (it's already in `.gitignore`) and store it according to your data-handling policy.

| Exit code | Meaning |
|---|---|
| 0 | Report produced and reconciled |
| 1 | Error (auth, permissions, month not yet ended, bad config) |
| 2 | Report produced but reconciliation FAILED. Don't share it until the cause is found |

Logs are JSON lines on stderr. Use `--plain-logs` for human-readable output and `--log-level DEBUG` for per-page detail.

## Configuration

Copy `finops.example.toml` to `finops.toml`. Defaults: NetAmortizedCost, USD, top 10 services, and flags at **±20% and at least $500**. An account is flagged only when its change clears both limits, which stops small accounts flooding the report.

## Tests

```bash
pytest                                   # or: python -m unittest discover -s tests
python scripts/make_sample_fixtures.py   # regenerate the synthetic fixture org
```

The tests use mocked AWS responses and need neither credentials nor network access. They cover:

- pagination, including groups for one month that are split across pages
- request shapes
- Decimal precision
- Organizations `State`/`Status` handling
- payer detection
- the flag thresholds
- the top-N/Other rollup, including services that only had spend in the prior month
- former-member name enrichment
- separation of credits and tax
- provisional detection
- reconciliation failure modes
- HTML escaping
- the CLI exit codes
- assume-role wiring

## Project layout

```
src/finops_report/
  cli.py              run / preflight / --dry-run
  config.py           thresholds, metric definitions, TOML loading
  period.py           month arithmetic (Cost Explorer End is exclusive)
  aws.py              session, assume-role, adaptive retries (boto3 imported lazily)
  sources/            cost_explorer.py, organizations.py, fixtures.py (replay + recorder), base.py
  analysis.py         MoM, flags, top-N + Other, drivers
  reconcile.py        reconciliation checks
  render/             html.py, markdown.py, tabular.py, narrative.py
iam/                  required-permissions.json, attach_to_existing_role.tf
tests/                unit and end-to-end tests, fixtures/sample
```

## Roadmap

- CUR 2.0 → Athena `CostSource`, for invoice-ID reconciliation, tags and cost categories
- Allocation of shared costs through Cost Categories
- A scheduled run (EventBridge → Lambda/Fargate) that delivers the report to S3 or email

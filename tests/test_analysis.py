import unittest
from datetime import date
from decimal import Decimal

import helpers  # noqa: F401
from finops_report.analysis import UNATTRIBUTED, build_report, build_service_lines, classify
from finops_report.config import ReportConfig, Thresholds
from finops_report.model import Account, Change, CostData, CostRow, Flag
from finops_report.period import ReportPeriod

P = ReportPeriod.from_month("2026-11")
OCT, NOV = date(2026, 10, 1), date(2026, 11, 1)
D = Decimal


def row(period, keys, amount, estimated=False):
    return CostRow(period, tuple(keys), {"NetAmortizedCost": D(str(amount)), "UnblendedCost": D(str(amount)), "AmortizedCost": D(str(amount))}, estimated)


class ClassifyTests(unittest.TestCase):
    t = Thresholds(pct=D("20"), abs_floor=D("500"))

    def test_needs_both_pct_and_floor(self):
        self.assertIsNone(classify(Change(D(100), D(300)), self.t))  # +200% but only $200
        self.assertIsNone(classify(Change(D(100000), D(110000)), self.t))  # $10k but only +10%
        self.assertEqual(classify(Change(D(1000), D(1500)), self.t), Flag.SPIKE)
        self.assertEqual(classify(Change(D(5000), D(2000)), self.t), Flag.DROP)

    def test_new_and_stopped(self):
        self.assertEqual(classify(Change(D(0), D(800)), self.t), Flag.NEW)
        self.assertEqual(classify(Change(D(900), D(0)), self.t), Flag.STOPPED)
        self.assertIsNone(classify(Change(D(0), D(100)), self.t))

    def test_negative_prior_uses_abs(self):
        c = Change(D(-1000), D(500))  # credits exceeded usage last month
        self.assertEqual(c.pct, D(150))
        self.assertEqual(classify(c, self.t), Flag.SPIKE)

    def test_pct_undefined_for_zero_prior(self):
        self.assertIsNone(Change(D(0), D(10)).pct)


class ServiceLineTests(unittest.TestCase):
    def test_top_n_other_and_shares(self):
        svcs = {f"S{i:02d}": {OCT: D(i), NOV: D(i * 2)} for i in range(1, 13)}
        svcs["Gone"] = {OCT: D(50)}  # prior-only service must land in Other, not vanish
        lines = build_service_lines(svcs, 10, P)
        self.assertEqual(len(lines), 11)
        self.assertEqual(lines[0].service, "S12")
        other = lines[-1]
        self.assertTrue(other.is_other)
        self.assertEqual(other.rolled_up_count, 3)
        self.assertEqual(sum(l.change.current for l in lines), sum(D(i * 2) for i in range(1, 13)))
        self.assertEqual(sum(l.change.prior for l in lines), sum(D(i) for i in range(1, 13)) + 50)
        self.assertAlmostEqual(float(sum(l.share for l in lines)), 100.0, places=6)

    def test_no_other_when_few_services(self):
        lines = build_service_lines({"A": {NOV: D(1)}}, 10, P)
        self.assertEqual(len(lines), 1)
        self.assertFalse(lines[0].is_other)

    def test_zero_total_share_is_none(self):
        lines = build_service_lines({"A": {OCT: D(5), NOV: D(0)}}, 10, P)
        self.assertIsNone(lines[0].share)


class BuildReportTests(unittest.TestCase):
    def setUp(self):
        self.cfg = ReportConfig()
        self.accounts = [
            Account("111", "payer", "ACTIVE", is_payer=True),
            Account("222", "prod", "ACTIVE"),
            Account("333", "closed-poc", "CLOSED"),
        ]
        self.data = CostData(
            account_service=[
                row(OCT, ["222", "EC2"], 1000), row(NOV, ["222", "EC2"], 2000),
                row(OCT, ["111", "AWS Support (Business)"], 100), row(NOV, ["111", "AWS Support (Business)"], 100),
                row(NOV, ["444", "S3"], 10),
                row(NOV, ["222", "NoService"], 5),
            ],
            account_record_type=[
                row(OCT, ["222", "Usage"], 1000), row(NOV, ["222", "Usage"], 2005),
                row(OCT, ["222", "Credit"], -300), row(NOV, ["222", "Credit"], -100),
                row(OCT, ["111", "Usage"], 100), row(NOV, ["111", "Usage"], 100),
                row(NOV, ["111", "Tax"], 20),
                row(NOV, ["444", "Usage"], 10),
            ],
            totals=[row(OCT, [], 800), row(NOV, [], 2035)],
            account_names={"444": "left-the-org"},
        )

    def test_report(self):
        r = build_report(self.cfg, P, self.accounts, "111", self.data)
        by = {a.account.account_id: a for a in r.accounts}
        self.assertTrue(r.reconciled, [c for c in r.checks if not c.passed])
        self.assertEqual(r.total.current, D(2035))
        # Former member enriched from DimensionValueAttributes.
        self.assertEqual(by["444"].account.state, "FORMER_MEMBER")
        self.assertEqual(by["444"].account.name, "left-the-org")
        # Closed account with no spend is still listed.
        self.assertEqual(by["333"].total.current, D(0))
        # Credits are separate from service spend.
        prod = by["222"]
        self.assertEqual(prod.service_total.current, D(2005))
        self.assertEqual(prod.adjustments["Credit"].current, D(-100))
        self.assertEqual(prod.total.current, D(1905))
        self.assertEqual(prod.flag, Flag.SPIKE)
        self.assertIn(UNATTRIBUTED, [s.service for s in prod.services])
        self.assertEqual(prod.drivers[0].service, "EC2")
        self.assertIn("$1,000", prod.explain("USD"))
        self.assertEqual(r.adjustments["Tax"].current, D(20))
        self.assertFalse(r.provisional)
        # Sorted by current spend.
        self.assertEqual(r.accounts[0].account.account_id, "222")

    def test_provisional_when_current_estimated(self):
        self.data.totals = [row(OCT, [], 800), row(NOV, [], 2035, estimated=True)]
        self.assertTrue(build_report(self.cfg, P, self.accounts, "111", self.data).provisional)

    def test_reconciliation_detects_mismatch(self):
        self.data.totals = [row(OCT, [], 800), row(NOV, [], 9999)]
        r = build_report(self.cfg, P, self.accounts, "111", self.data)
        self.assertFalse(r.reconciled)
        failed = [c for c in r.checks if not c.passed]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].period, "November 2026")
        self.assertEqual(failed[0].difference, D(2035) - D(9999))

    def test_reconciliation_detects_missing_service_rows(self):
        # Usage recorded in record-type query but absent from service query.
        self.data.account_record_type.append(row(NOV, ["222", "Usage"], 50))
        self.data.totals = [row(OCT, [], 800), row(NOV, [], 2085)]
        r = build_report(self.cfg, P, self.accounts, "111", self.data)
        failed = [c for c in r.checks if not c.passed]
        self.assertEqual([c.name for c in failed], ["Service spend + credits/refunds/tax = account totals"])
        self.assertIn("222", failed[0].detail)


if __name__ == "__main__":
    unittest.main()

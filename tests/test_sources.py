import unittest
from datetime import date
from decimal import Decimal

from helpers import METRICS, MockCEClient, MockOrgClient, ce_page, org_account, total_page
from finops_report.period import ReportPeriod
from finops_report.sources.cost_explorer import CostExplorerSource, build_requests, parse_pages
from finops_report.sources.organizations import OrganizationsSource

P = ReportPeriod.from_month("2026-11")
ADJ = ["Credit", "Refund", "Tax"]


class BuildRequestsTests(unittest.TestCase):
    def test_shapes(self):
        reqs = build_requests(P, METRICS, ADJ)
        self.assertEqual(set(reqs), {"account_service", "account_record_type", "total"})
        for r in reqs.values():
            self.assertEqual(r["TimePeriod"], {"Start": "2026-10-01", "End": "2026-12-01"})  # End exclusive
            self.assertEqual(r["Granularity"], "MONTHLY")
            self.assertEqual(r["Metrics"], METRICS)
        self.assertEqual([g["Key"] for g in reqs["account_service"]["GroupBy"]], ["LINKED_ACCOUNT", "SERVICE"])
        self.assertEqual(reqs["account_service"]["Filter"]["Not"]["Dimensions"]["Values"], ADJ)
        self.assertNotIn("Filter", reqs["account_record_type"])
        self.assertNotIn("GroupBy", reqs["total"])


class CostExplorerSourceTests(unittest.TestCase):
    def _client(self):
        return MockCEClient(
            {
                "account_service": [
                    ce_page({"2026-10-01": [(["1", "EC2"], 100)], "2026-11-01": [(["1", "EC2"], 150)]}, names={"1": "one"}),
                    # Second page continues November: groups for one period split across pages.
                    ce_page({"2026-11-01": [(["2", "S3"], 20)]}, names={"2": "two"}),
                ],
                "account_record_type": [
                    ce_page({"2026-10-01": [(["1", "Usage"], 100)], "2026-11-01": [(["1", "Usage"], 150), (["2", "Usage"], 20)]})
                ],
                "total": [total_page(100, 170)],
            }
        )

    def test_pagination_and_merge(self):
        client = self._client()
        data = CostExplorerSource(client).fetch(P, METRICS, ADJ)
        self.assertEqual(data.api_calls, 4)  # 2 pages + 1 + 1
        tokens = [r.get("NextPageToken") for r in client.requests]
        self.assertEqual(tokens, [None, "tok-1", None, None])
        nov = [r for r in data.account_service if r.period_start == date(2026, 11, 1)]
        self.assertEqual({r.keys for r in nov}, {("1", "EC2"), ("2", "S3")})
        self.assertEqual(data.account_names, {"1": "one", "2": "two"})
        self.assertEqual(sum(r.amounts["NetAmortizedCost"] for r in data.totals), Decimal("270"))

    def test_amounts_are_decimal(self):
        rows, _ = parse_pages([ce_page({"2026-11-01": [(["1", "EC2"], "0.1000000001")]})], METRICS)
        self.assertIsInstance(rows[0].amounts["NetAmortizedCost"], Decimal)
        self.assertEqual(rows[0].amounts["NetAmortizedCost"], Decimal("0.1000000001"))

    def test_estimated_flag_and_empty_total(self):
        rows, _ = parse_pages([total_page(1, 2, estimated=True)], METRICS)
        self.assertFalse(rows[0].estimated)
        self.assertTrue(rows[1].estimated)
        empty = {"ResultsByTime": [{"TimePeriod": {"Start": "2026-11-01", "End": "2026-12-01"}, "Total": {}, "Groups": []}]}
        rows, _ = parse_pages([empty], METRICS)
        self.assertEqual(rows[0].amounts["NetAmortizedCost"], Decimal(0))

    def test_runaway_pagination_guard(self):
        class Loop:
            def get_cost_and_usage(self, **_):
                return {"ResultsByTime": [], "NextPageToken": "again"}

        import finops_report.sources.cost_explorer as ce

        old, ce.MAX_PAGES = ce.MAX_PAGES, 3
        try:
            with self.assertRaises(RuntimeError):
                CostExplorerSource(Loop()).fetch(P, METRICS, ADJ)
        finally:
            ce.MAX_PAGES = old


class OrganizationsSourceTests(unittest.TestCase):
    def test_paged_accounts_states_and_payer(self):
        client = MockOrgClient(
            [
                [org_account("111111111111", "payer"), org_account("2", "susp", "SUSPENDED")],
                [org_account("3", "closed", "CLOSED"), org_account("4", "legacy", "ACTIVE", legacy_status_only=True)],
            ]
        )
        src = OrganizationsSource(client)
        accts = {a.account_id: a for a in src.list_accounts()}
        self.assertEqual(len(accts), 4)
        self.assertTrue(accts["111111111111"].is_payer)
        self.assertEqual(accts["2"].state, "SUSPENDED")
        self.assertEqual(accts["3"].state, "CLOSED")  # State preferred over deprecated Status
        self.assertEqual(accts["4"].state, "ACTIVE")  # falls back to Status
        self.assertEqual(accts["3"].joined, "2024-01-01")


if __name__ == "__main__":
    unittest.main()

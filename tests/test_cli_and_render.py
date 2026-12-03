import contextlib
import csv
import io
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from helpers import SAMPLE_FIXTURES
from finops_report import cli
from finops_report.analysis import build_report
from finops_report.config import ReportConfig
from finops_report.model import Account, CostData
from finops_report.period import ReportPeriod
from finops_report.render.html import render_html


def run(argv, today=date(2026, 12, 2)):
    args = cli.parse_args(argv)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = cli.cmd_run(args, today=today)
    return code, buf.getvalue()


class EndToEndFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_full_run(self):
        code, _ = run(["run", "--month", "2026-11", "--fixtures", str(SAMPLE_FIXTURES), "--out", str(self.tmp)])
        self.assertEqual(code, cli.EXIT_OK)
        out = self.tmp / "2026-11"
        for name in ("summary.md", "summary.html", "account_mom.csv", "account_top_services.csv", "adjustments.csv", "reconciliation.csv", "report.json", "run_metadata.json"):
            self.assertTrue((out / name).exists(), name)
        meta = json.loads((out / "run_metadata.json").read_text())
        self.assertTrue(meta["reconciled"])
        self.assertEqual(meta["metric"], "NetAmortizedCost")
        self.assertIn("summary.html", meta["files"])

        mom = list(csv.DictReader((out / "account_mom.csv").read_text().splitlines()))
        states = {r["account_id"]: r["state"] for r in mom}
        self.assertEqual(states["777777777777"], "FORMER_MEMBER")
        self.assertEqual(states["555555555555"], "SUSPENDED")
        self.assertEqual(states["999999999999"], "CLOSED")
        flags = {r["account_name"]: r["flag"] for r in mom}
        self.assertEqual(flags["prod-wealth-platform"], "SPIKE")
        self.assertEqual(flags["new-ai-lab"], "NEW")
        self.assertEqual(flags["dev-sandbox"], "SPIKE")  # expiring credit
        self.assertEqual(flags["data-analytics"], "DROP")

        svc = list(csv.DictReader((out / "account_top_services.csv").read_text().splitlines()))
        prod = [r for r in svc if r["account_id"] == "222222222222"]
        self.assertEqual(len(prod), 11)  # top 10 + Other
        self.assertTrue(prod[-1]["service"].startswith("Other ("))

        md = (out / "summary.md").read_text()
        self.assertIn("Reconciliation: all 6 checks passed", md)

    def test_dry_run_makes_no_calls(self):
        code, stdout = run(["run", "--month", "2026-11", "--dry-run", "--out", str(self.tmp)])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(len(json.loads(stdout)["requests"]), 3)
        self.assertFalse((self.tmp / "2026-11").exists())

    def test_incomplete_month_refused(self):
        code, _ = run(["run", "--month", "2026-12", "--fixtures", str(SAMPLE_FIXTURES), "--out", str(self.tmp)])
        self.assertEqual(code, cli.EXIT_ERROR)

    def test_unreconciled_exit_code(self):
        fx = self.tmp / "fx"
        shutil.copytree(SAMPLE_FIXTURES, fx)
        p = fx / "ce_total_page1.json"
        data = json.loads(p.read_text())
        data["ResultsByTime"][1]["Total"]["NetAmortizedCost"]["Amount"] = "1.00"
        p.write_text(json.dumps(data))
        code, _ = run(["run", "--month", "2026-11", "--fixtures", str(fx), "--out", str(self.tmp / "o")])
        self.assertEqual(code, cli.EXIT_UNRECONCILED)
        self.assertIn("FAILED", (self.tmp / "o" / "2026-11" / "summary.md").read_text())

    def test_fixture_period_mismatch_detected(self):
        code = None
        with self.assertRaises(ValueError):
            args = cli.parse_args(["run", "--month", "2026-12", "--fixtures", str(SAMPLE_FIXTURES), "--out", str(self.tmp), "--allow-incomplete-month"])
            with contextlib.redirect_stderr(io.StringIO()):
                code = cli.cmd_run(args, today=date(2027, 1, 5))
        self.assertIsNone(code)


class HtmlSafetyTests(unittest.TestCase):
    def test_account_names_are_escaped(self):
        cfg = ReportConfig()
        p = ReportPeriod.from_month("2026-11")
        r = build_report(cfg, p, [Account("1", "<script>alert(1)</script>", "ACTIVE")], "1", CostData([], [], []))
        html = render_html(r, cfg)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)


if __name__ == "__main__":
    unittest.main()

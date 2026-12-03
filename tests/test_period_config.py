import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
import tempfile

import helpers  # noqa: F401  (adds src to sys.path)
from finops_report.config import ReportConfig
from finops_report.period import ReportPeriod


class PeriodTests(unittest.TestCase):
    def test_from_month(self):
        p = ReportPeriod.from_month("2026-11")
        self.assertEqual(p.current_start, date(2026, 11, 1))
        self.assertEqual(p.current_end, date(2026, 12, 1))
        self.assertEqual(p.prior_start, date(2026, 10, 1))
        self.assertEqual(p.label, "November 2026")

    def test_year_boundaries(self):
        jan = ReportPeriod.from_month("2027-01")
        self.assertEqual(jan.prior_start, date(2026, 12, 1))
        dec = ReportPeriod.from_month("2026-12")
        self.assertEqual(dec.current_end, date(2027, 1, 1))

    def test_invalid(self):
        for bad in ("2026-13", "2026/11", "26-11", ""):
            with self.assertRaises(ValueError):
                ReportPeriod.from_month(bad)

    def test_previous_full_month_and_completeness(self):
        p = ReportPeriod.previous_full_month(date(2026, 12, 2))
        self.assertEqual(p.key, "2026-11")
        self.assertTrue(p.is_complete(date(2026, 12, 1)))
        self.assertFalse(ReportPeriod.from_month("2026-12").is_complete(date(2026, 12, 2)))


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = ReportConfig()
        self.assertEqual(cfg.metric, "NetAmortizedCost")
        self.assertEqual(cfg.query_metrics[0], "NetAmortizedCost")
        self.assertEqual(len(cfg.query_metrics), len(set(cfg.query_metrics)))

    def test_invalid_metric(self):
        with self.assertRaises(ValueError):
            ReportConfig(metric="Cheapest")

    def test_toml(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.toml"
            p.write_text('metric = "UnblendedCost"\ntop_n = 5\n[thresholds]\npct = 15\nabs_floor = 1000\n')
            cfg = ReportConfig.from_toml(p)
        self.assertEqual(cfg.metric, "UnblendedCost")
        self.assertEqual(cfg.top_n, 5)
        self.assertEqual(cfg.thresholds.pct, Decimal("15"))
        self.assertEqual(cfg.thresholds.abs_floor, Decimal("1000"))


if __name__ == "__main__":
    unittest.main()

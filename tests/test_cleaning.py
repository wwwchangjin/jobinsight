from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.cleaning import assess_quality, clean_text, parse_salary


class CleaningTests(unittest.TestCase):
    def test_clean_text_and_missing_markers(self) -> None:
        self.assertEqual(clean_text("  高级\n会计  "), "高级 会计")
        self.assertIsNone(clean_text("暂无"))
        self.assertIsNone(clean_text(None))

    def test_monthly_salary_and_extra_months(self) -> None:
        result = parse_salary("10K-20K·13薪/月")
        self.assertEqual((result.minimum, result.maximum), (10_000.0, 20_000.0))
        self.assertEqual(result.period, "month")
        self.assertEqual(result.months, 13)

    def test_mixed_units(self) -> None:
        result = parse_salary("8千-1.2万/月")
        self.assertEqual((result.minimum, result.maximum), (8_000.0, 12_000.0))
        self.assertEqual(result.period, "month")

    def test_year_day_and_hour_are_not_mixed(self) -> None:
        yearly = parse_salary("20-30万/年")
        daily = parse_salary("300-500元/天")
        hourly = parse_salary("25元/小时")
        self.assertEqual((yearly.minimum, yearly.maximum, yearly.period), (200_000, 300_000, "year"))
        self.assertEqual((daily.minimum, daily.maximum, daily.period), (300, 500, "day"))
        self.assertEqual((hourly.minimum, hourly.maximum, hourly.period), (25, 25, "hour"))

    def test_negotiable_salary_is_not_zero(self) -> None:
        result = parse_salary("面议")
        self.assertEqual(result.raw, "面议")
        self.assertIsNone(result.minimum)
        self.assertIsNone(result.maximum)

    def test_unrecognized_salary_preserves_raw_text(self) -> None:
        result = parse_salary("按能力定薪")
        self.assertEqual(result.raw, "按能力定薪")
        self.assertIsNone(result.minimum)

    def test_quality_records_missing_fields(self) -> None:
        status, missing = assess_quality(
            {
                "job_id": "1",
                "source_url": "https://example.test/1",
                "company_name": None,
                "job_title": "行政专员",
                "job_description": None,
            }
        )
        self.assertEqual(status, "partial")
        self.assertIn("company_name", missing)
        self.assertIn("job_description", missing)


if __name__ == "__main__":
    unittest.main()


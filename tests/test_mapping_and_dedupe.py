from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.collectors.gugudata import DEMO_URL, GuGuDataDemoCollector
from jobinsight.dedupe import job_dedupe_key


class MappingAndDedupeTests(unittest.TestCase):
    def test_gugudata_mapping_keeps_industry_separate(self) -> None:
        raw = {
            "PositionId": "p-1",
            "OrganizationName": "某职业学校",
            "PositionName": "财务会计",
            "PositionCategory": "财务人员",
            "Province": "广东",
            "City": "广州",
            "PositionDescription": "负责账务处理与报表编制。",
            "EducationRequirement": "本科",
            "ExperienceRequirement": "2年以上",
            "PublishedAt": "2026-09-01 08:00:00.000",
        }
        job = GuGuDataDemoCollector().normalize(raw)
        self.assertEqual(job.job_id, "p-1")
        self.assertEqual(job.source_url, DEMO_URL)
        self.assertEqual(job.occupation_category, "财务人员")
        self.assertIsNone(job.industry)
        self.assertEqual(job.education, "本科")
        self.assertEqual(job.salary_raw, None)
        self.assertEqual(job.quality_status, "partial")
        self.assertIn("salary_raw", job.missing_fields)

    def test_dedupe_key_is_whitespace_and_nfkc_stable(self) -> None:
        first = job_dedupe_key("Ａ公司", " 数据 分析师 ", "广东", "深圳", "分析 数据")
        second = job_dedupe_key("A公司", "数据 分析师", "广东", "深圳", "分析   数据")
        self.assertEqual(first, second)

    def test_distinct_occupations_do_not_use_title_inference(self) -> None:
        raw = {
            "PositionId": "p-2",
            "OrganizationName": "某单位",
            "PositionName": "经理",
            "PositionCategory": "物流服务人员",
            "PositionDescription": "负责仓储与运输协调。",
        }
        job = GuGuDataDemoCollector().normalize(raw)
        self.assertEqual(job.occupation_category, "物流服务人员")
        self.assertIsNone(job.industry)
        self.assertIsNone(job.education)


if __name__ == "__main__":
    unittest.main()


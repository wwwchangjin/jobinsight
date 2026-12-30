from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.boss_validation import validate_boss_json  # noqa: E402
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector  # noqa: E402
from jobinsight.config import get_source_policy  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402


class BossCompanyMappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.list_path = self.root / "jobs.json"
        self.detail_path = self.root / "details.json"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write(
        self,
        jobs: list[dict],
        details: list[dict] | None = None,
    ) -> None:
        self.list_path.write_text(
            json.dumps(
                {
                    "keyword": "Python 开发",
                    "city": "上海",
                    "jobs": jobs,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        if details is not None:
            self.detail_path.write_text(
                json.dumps(details, ensure_ascii=False), encoding="utf-8"
            )

    def _base_job(self, job_id: str = "company-test-001", **updates):
        job = {
            "job_id": job_id,
            "title": "合成 Python 岗位",
            "salary": "10-15K",
            "location": "上海·测试区",
            "tags": "1-3年 | 本科",
            "job_link": f"https://example.invalid/{job_id}",
        }
        job.update(updates)
        return job

    def _collector(self, *, with_details: bool = False) -> BossZhipinJSONCollector:
        return BossZhipinJSONCollector(
            self.list_path,
            self.detail_path if with_details else None,
            occupation_category="软件开发",
            search_keyword="Python 开发",
        )

    def test_native_list_brand_name_legacy_field_is_extracted(self) -> None:
        self._write([self._base_job(boss_name="合成企业品牌")])
        collector = self._collector()
        record = collector.normalize(collector.request_page(1).records[0])
        self.assertEqual(record.company_name, "合成企业品牌")

    def test_detail_company_has_priority_over_list_company(self) -> None:
        self._write(
            [self._base_job(boss_name="列表企业品牌")],
            [
                {
                    "job_id": "company-test-001",
                    "company": "详情企业名称",
                    "jd": "完整合成 JD。" * 30,
                }
            ],
        )
        collector = self._collector(with_details=True)
        record = collector.normalize(collector.request_page(1).records[0])
        self.assertEqual(record.company_name, "详情企业名称")

    def test_recruiter_fields_are_not_used_as_company(self) -> None:
        self._write(
            [
                self._base_job(
                    recruiter_name="合成招聘者",
                    boss_title="招聘负责人",
                    encrypt_boss_id="synthetic-recruiter-id",
                )
            ]
        )
        collector = self._collector()
        record = collector.normalize(collector.request_page(1).records[0])
        self.assertIsNone(record.company_name)

    def test_missing_company_fields_remain_null(self) -> None:
        self._write([self._base_job()])
        collector = self._collector()
        record = collector.normalize(collector.request_page(1).records[0])
        self.assertIsNone(record.company_name)

    def test_repeat_list_only_import_is_idempotent_and_preserves_full_jd(self) -> None:
        self._write(
            [self._base_job(boss_name="合成企业品牌")],
            [
                {
                    "job_id": "company-test-001",
                    "company": "合成企业品牌",
                    "jd": "需要保护的完整合成 JD。" * 30,
                }
            ],
        )
        database = Database(self.root / "company-mapping.db")
        first = run_collection(self._collector(with_details=True), database)
        second = run_collection(self._collector(with_details=False), database)
        self.assertEqual(first.jobs_inserted, 1)
        self.assertEqual(second.jobs_inserted, 0)
        self.assertEqual(second.duplicates, 1)
        with database.connect() as connection:
            row = connection.execute(
                "SELECT company_name, detail_status, job_description FROM jobs"
            ).fetchone()
        self.assertEqual(row["company_name"], "合成企业品牌")
        self.assertEqual(row["detail_status"], "full_jd")
        self.assertTrue(row["job_description"])

    def test_preflight_reports_list_and_detail_company_coverage(self) -> None:
        self._write(
            [
                self._base_job("company-test-001", boss_name="合成企业品牌"),
                self._base_job(
                    "company-test-002",
                    boss_title="招聘负责人",
                    encrypt_boss_id="synthetic-recruiter-id",
                ),
            ],
            [
                {
                    "job_id": "company-test-001",
                    "company": "合成企业品牌",
                    "jd": "完整合成 JD。" * 30,
                }
            ],
        )
        report = validate_boss_json(
            self.list_path,
            self.detail_path,
            occupation_category="软件开发",
        )
        self.assertEqual(report["list"]["company_nonempty"], 1)
        self.assertEqual(report["list"]["company_field_counts"]["boss_name"], 1)
        self.assertEqual(report["details"]["company_nonempty"], 1)
        self.assertNotIn("boss_name", report["sensitive"]["context_key_counts"])
        self.assertEqual(
            report["sensitive"]["context_key_counts"]["boss_title"], 1
        )

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "boss" / "202611" / "shanghai_python" / "jobs.json").is_file(),
        "需要本地 BOSS 批次数据",
    )
    def test_existing_platform_json_recovers_all_fifteen_companies(self) -> None:
        directory = (
            ROOT
            / "data"
            / "raw"
            / "boss"
            / "202611"
            / "shanghai_python"
        )
        collector = BossZhipinJSONCollector(
            directory / "jobs.json",
            directory / "details.json",
            policy=get_source_policy("boss_zhipin"),
            occupation_category="软件开发",
            search_keyword="Python 开发",
        )
        page = collector.request_page(1)
        normalized = [collector.normalize(row) for row in page.records]
        self.assertEqual(len(normalized), 15)
        self.assertEqual(sum(bool(row.company_name) for row in normalized), 15)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.db import Database  # noqa: E402
from jobinsight.models import JobRecord, SourcePolicy  # noqa: E402
from jobinsight.quality import CLEANING_VERSION, clean_jd_text  # noqa: E402
from jobinsight.services import run_jd_quality_pipeline  # noqa: E402


class JDDeterministicCleaningTests(unittest.TestCase):
    def test_unicode_nfkc_normalization(self) -> None:
        result = clean_jd_text("熟悉Ｐｙｔｈｏｎ，薪资１２Ｋ。" * 10)
        self.assertIn("Python", result.cleaned_jd)
        self.assertIn("12K", result.cleaned_jd)
        self.assertIn("unicode_nfkc_normalized", result.quality_flags)

    def test_html_tags_are_removed_without_losing_text(self) -> None:
        result = clean_jd_text(
            "<div><h2>岗位职责</h2><p>负责财务核算与月度结账。</p></div>" * 5
        )
        self.assertNotIn("<div", result.cleaned_jd)
        self.assertIn("负责财务核算", result.cleaned_jd)
        self.assertIn("html_removed", result.quality_flags)

    def test_javascript_and_css_noise_are_removed(self) -> None:
        text = (
            "岗位职责：负责系统开发、测试和维护，保证交付质量。\n"
            "document.querySelector('.job').click();\n"
            ".banner { display:none; color:red; }\n"
            "任职要求：熟悉 Python、SQL 和 Git，有良好的沟通协作能力。" * 3
        )
        result = clean_jd_text(text)
        self.assertNotIn("querySelector", result.cleaned_jd)
        self.assertNotIn("display:none", result.cleaned_jd)
        self.assertIn("Python", result.cleaned_jd)
        self.assertIn("plain_script_or_css_noise", result.quality_flags)

    def test_mobile_phone_is_redacted(self) -> None:
        result = clean_jd_text("岗位职责和任职要求说明。" * 10 + "联系电话：13812345678")
        self.assertNotIn("13812345678", result.cleaned_jd)
        self.assertIn("[PHONE_REDACTED]", result.cleaned_jd)
        self.assertEqual(result.metrics["contact_redactions"]["mobile_phone"], 1)

    def test_email_is_redacted(self) -> None:
        result = clean_jd_text("完整岗位职责说明。" * 12 + "投递邮箱：test@example.com")
        self.assertNotIn("test@example.com", result.cleaned_jd)
        self.assertIn("[EMAIL_REDACTED]", result.cleaned_jd)
        self.assertEqual(result.metrics["contact_redactions"]["email"], 1)

    def test_wechat_and_qq_are_redacted(self) -> None:
        result = clean_jd_text(
            "完整岗位职责与任职要求。" * 12 + "微信：Recruit_2026，QQ号：12345678"
        )
        self.assertNotIn("Recruit_2026", result.cleaned_jd)
        self.assertNotIn("12345678", result.cleaned_jd)
        self.assertIn("[WECHAT_REDACTED]", result.cleaned_jd)
        self.assertIn("[QQ_REDACTED]", result.cleaned_jd)

    def test_normal_job_skills_are_preserved(self) -> None:
        text = "熟悉 JavaScript、CSS、C++、C#、微信小程序开发和 Git。" * 8
        result = clean_jd_text(text)
        for skill in ("JavaScript", "CSS", "C++", "C#", "微信小程序", "Git"):
            self.assertIn(skill, result.cleaned_jd)
        self.assertNotIn("ambiguous_contact_requires_review", result.quality_flags)

    def test_repeated_paragraph_is_detected_and_removed(self) -> None:
        paragraph = "负责仓储物流计划、库存核对以及跨部门沟通协调。"
        result = clean_jd_text(f"{paragraph}\n\n{paragraph}\n\n任职要求：认真负责。" * 3)
        self.assertIn("internal_repetition_removed", result.quality_flags)
        self.assertGreater(result.metrics["repeated_paragraphs_removed"], 0)
        self.assertLess(result.cleaned_length, result.original_length)

    def test_empty_jd_is_needs_review(self) -> None:
        result = clean_jd_text(" \u200b\n\t")
        self.assertEqual(result.cleaned_jd, "")
        self.assertEqual(result.cleaning_status, "needs_review")
        self.assertIn("empty_jd", result.quality_flags)

    def test_obvious_truncation_is_detected(self) -> None:
        result = clean_jd_text("岗位职责：负责课程设计、课堂教学和学生管理..." * 3)
        self.assertIn("suspected_truncation", result.quality_flags)
        self.assertEqual(result.cleaning_status, "needs_review")

    def test_length_statistics_are_exact_for_input_and_output(self) -> None:
        text = "负责平面设计与品牌视觉规范维护。" * 10 + "\u200b"
        result = clean_jd_text(text)
        self.assertEqual(result.original_length, len(text))
        self.assertEqual(result.cleaned_length, len(result.cleaned_jd))
        self.assertLess(result.cleaned_length, result.original_length)


class JDQualityPipelineTests(unittest.TestCase):
    OCCUPATIONS = (
        ("软件开发", "Python 开发工程师"),
        ("金融财会", "财务会计"),
        ("市场营销", "市场专员"),
        ("人力资源", "招聘专员"),
        ("教育", "课程教师"),
        ("制造工程", "机械工程师"),
        ("物流供应链", "物流专员"),
        ("设计新媒体", "平面设计师"),
    )

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = Database(self.root / "quality.db")
        self.output = self.root / "processed"
        self.database.initialize()
        policy = SourcePolicy(
            name="boss_zhipin",
            kind="synthetic_f1_test",
            base_url="https://example.invalid/",
            license_status="pending",
            collection_allowed=False,
            llm_processing_allowed=True,
            display_allowed=False,
            dataset_type="synthetic_test",
        )
        source_id = self.database.register_source(policy)
        run_id = self.database.start_run(source_id)
        for index, (category, title) in enumerate(self.OCCUPATIONS, 1):
            job_id = f"f1-{index:02d}"
            description = (
                f"岗位职责：负责{title}相关工作，按计划完成任务并保证交付质量。\n"
                "任职要求：具备专业能力、沟通协作能力和责任心，能够使用常用办公工具。"
            ) * 3
            raw_id, _ = self.database.save_raw_job(
                source_id=source_id,
                run_id=run_id,
                source_record_id=job_id,
                source_url=f"https://example.invalid/{job_id}",
                payload={
                    "job_id": job_id,
                    "metadata": {"keyword": title},
                    "detail": {"jd": description},
                },
            )
            self.database.upsert_job(
                JobRecord(
                    job_id=job_id,
                    source="boss_zhipin",
                    source_url=f"https://example.invalid/{job_id}",
                    company_name="合成公司",
                    job_title=title,
                    occupation_category=category,
                    city="测试市",
                    salary_raw="10-15K",
                    education="本科",
                    experience="1-3年",
                    job_description=description,
                    detail_status="full_jd",
                    quality_status="complete",
                    missing_fields=[],
                    dedupe_key=f"dedupe-{index}",
                ),
                raw_id,
            )
        self.database.finish_run(run_id, status="success")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_pipeline_preserves_database_and_associates_every_job_id(self) -> None:
        with self.database.connect() as connection:
            before = [
                tuple(row)
                for row in connection.execute(
                    "SELECT job_id, job_description FROM jobs ORDER BY job_id"
                )
            ]
        report = run_jd_quality_pipeline(self.database.path, self.output)
        with self.database.connect() as connection:
            after = [
                tuple(row)
                for row in connection.execute(
                    "SELECT job_id, job_description FROM jobs ORDER BY job_id"
                )
            ]
        records = [
            json.loads(line)
            for line in (self.output / "cleaned_jds.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        self.assertEqual(before, after)
        self.assertTrue(report["data_protection"]["jobs_rows_unchanged"])
        self.assertTrue(report["data_protection"]["raw_rows_unchanged"])
        self.assertEqual({row["job_id"] for row in records}, {row[0] for row in before})
        self.assertTrue(all(row["cleaning_version"] == CLEANING_VERSION for row in records))

    def test_repeated_run_produces_identical_cleaned_jsonl(self) -> None:
        run_jd_quality_pipeline(self.database.path, self.output)
        first = (self.output / "cleaned_jds.jsonl").read_bytes()
        run_jd_quality_pipeline(self.database.path, self.output)
        second = (self.output / "cleaned_jds.jsonl").read_bytes()
        self.assertEqual(first, second)

    def test_exact_duplicate_across_jobs_is_flagged_without_deletion(self) -> None:
        with self.database.connect() as connection:
            first_jd = connection.execute(
                "SELECT job_description FROM jobs WHERE job_id='f1-01'"
            ).fetchone()[0]
            connection.execute(
                "UPDATE jobs SET job_description=? WHERE job_id='f1-02'",
                (first_jd,),
            )
            connection.commit()
        report = run_jd_quality_pipeline(self.database.path, self.output)
        records = [
            json.loads(line)
            for line in (self.output / "cleaned_jds.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        duplicates = [
            row
            for row in records
            if "exact_duplicate_across_jobs" in row["quality_flags"]
        ]
        self.assertEqual(report["duplicates"]["exact_duplicate_groups"], 1)
        self.assertEqual(report["duplicates"]["exact_duplicate_records"], 2)
        self.assertEqual(len(duplicates), 2)
        self.assertTrue(all(row["cleaning_status"] == "needs_review" for row in duplicates))
        self.assertEqual(report["output"]["records"], 8)

    def test_all_eight_occupations_are_processed(self) -> None:
        report = run_jd_quality_pipeline(self.database.path, self.output)
        categories = {
            row["occupation_category"]
            for row in report["input"]["occupation_distribution"]
        }
        self.assertEqual(categories, {category for category, _title in self.OCCUPATIONS})
        self.assertEqual(report["input"]["full_jd"], 8)
        self.assertEqual(report["output"]["records"], 8)
        self.assertEqual(report["deepseek_calls"], 0)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.cli import build_live_command, main  # noqa: E402
from jobinsight.collectors.boss_tasks import (  # noqa: E402
    BossOccupationMapping,
    BossTaskConfigurationError,
    BossTaskManifest,
    KeywordMapping,
    create_batch_plan,
    load_manifest,
    resolve_output_path,
    validate_unique_outputs,
)
from jobinsight.collectors.boss_validation import (  # noqa: E402
    require_valid_preflight,
    validate_boss_json,
)
from jobinsight.collectors.boss_zhipin import SYNTHETIC_POLICY  # noqa: E402
from jobinsight.db import (  # noqa: E402
    Database,
    JobClassificationConflictError,
)
from jobinsight.models import JobRecord  # noqa: E402
from scripts.rehearse_schema_migration import rehearse_schema_migration  # noqa: E402


def make_record(**overrides) -> JobRecord:
    values = {
        "job_id": "job-001",
        "source": "boss_zhipin_synthetic",
        "source_url": "https://example.invalid/job/1",
        "company_name": "示例公司",
        "job_title": "Python 开发",
        "industry": "软件",
        "occupation_category": "软件开发",
        "province": "上海",
        "city": "上海",
        "salary_raw": "15-20K",
        "salary_min": 15000.0,
        "salary_max": 20000.0,
        "salary_period": "month",
        "salary_months": 13,
        "education": "本科",
        "experience": "3-5年",
        "employment_type": "全职",
        "job_description": "这是完整的合成岗位说明，用于验证数据库合并规则。",
        "detail_status": "full_jd",
        "published_at": None,
        "collected_at": "2026-11-13T00:00:00+00:00",
        "quality_status": "complete",
        "missing_fields": [],
        "dedupe_key": "fixture-key",
    }
    values.update(overrides)
    return JobRecord(**values)


class StageE1MappingAndManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_mapping_has_sixteen_keywords_and_eight_categories(self) -> None:
        mapping = BossOccupationMapping.load()
        self.assertEqual(len(mapping.entries), 16)
        self.assertEqual(len(mapping.categories), 8)
        self.assertEqual(mapping.resolve("Python 开发").occupation_category, "软件开发")
        self.assertEqual(mapping.resolve("hr").occupation_category, "人力资源")

    def test_unknown_keyword_is_rejected(self) -> None:
        with self.assertRaisesRegex(BossTaskConfigurationError, "Unknown"):
            BossOccupationMapping.load().resolve("未登记职业")

    def test_mapping_conflict_is_rejected(self) -> None:
        with self.assertRaisesRegex(BossTaskConfigurationError, "conflict"):
            BossOccupationMapping(
                [
                    KeywordMapping("Python 开发", "软件开发", "python"),
                    KeywordMapping(" python   开发 ", "教育", "python-other"),
                ]
            )

    def test_first_round_plan_has_unique_isolated_outputs(self) -> None:
        paths = create_batch_plan(
            batch_id="202611",
            city="上海",
            city_slug="shanghai",
            root=self.root,
            created_at="2026-11-13T00:00:00+08:00",
        )
        self.assertEqual(len(paths), 16)
        validate_unique_outputs(paths)
        outputs = set()
        for path in paths:
            manifest = load_manifest(path)
            self.assertEqual(manifest.task_status, "planned")
            self.assertEqual(manifest.pages, 1)
            self.assertEqual(manifest.max_details, 5)
            self.assertFalse(resolve_output_path(path, manifest.list_output).exists())
            for value in (manifest.list_output, manifest.detail_output):
                outputs.add(resolve_output_path(path, value))
        self.assertEqual(len(outputs), 32)

    def test_plan_refuses_to_overwrite_existing_manifest(self) -> None:
        kwargs = dict(
            batch_id="202611",
            city="上海",
            city_slug="shanghai",
            root=self.root,
            created_at="2026-11-13T00:00:00+08:00",
        )
        create_batch_plan(**kwargs)
        with self.assertRaises(FileExistsError):
            create_batch_plan(**kwargs)

    def test_manifest_parameter_validation(self) -> None:
        with self.assertRaisesRegex(BossTaskConfigurationError, "max_details"):
            BossTaskManifest(
                task_id="bad",
                keyword="Python 开发",
                occupation_category="软件开发",
                city="上海",
                pages=1,
                max_details=0,
                created_at="2026-11-13T00:00:00+08:00",
                collector_version="2.4.0",
                list_output="jobs.json",
                detail_output="details.json",
            ).validate()

    def test_manifest_classification_conflict_is_rejected(self) -> None:
        path = self.root / "manifest.json"
        path.write_text(
            json.dumps(
                BossTaskManifest(
                    task_id="conflict",
                    keyword="Python 开发",
                    occupation_category="教育",
                    city="上海",
                    pages=1,
                    max_details=5,
                    created_at="2026-11-13T00:00:00+08:00",
                    collector_version="2.4.0",
                    list_output="jobs.json",
                    detail_output="details.json",
                ).as_dict(),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(BossTaskConfigurationError, "conflict"):
            load_manifest(path)

    def test_live_preview_command_uses_manifest_parameters(self) -> None:
        path = create_batch_plan(
            batch_id="202611",
            city="上海",
            city_slug="shanghai",
            root=self.root,
            created_at="2026-11-13T00:00:00+08:00",
        )[0]
        command = build_live_command(
            argparse.Namespace(manifest=path, detail=True, execute=False)
        )
        manifest = load_manifest(path)
        self.assertIn(manifest.keyword, command)
        self.assertIn(str(manifest.pages), command)
        self.assertIn(str(manifest.max_details), command)
        self.assertIn(str(resolve_output_path(path, "jobs.json")), command)


class StageE1DatabaseProtectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "protected.db")
        self.database.initialize()
        self.source_id = self.database.register_source(SYNTHETIC_POLICY)
        self.run_id = self.database.start_run(self.source_id)
        self.raw_counter = 0

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _upsert(self, record: JobRecord) -> bool:
        self.raw_counter += 1
        raw_id, _ = self.database.save_raw_job(
            source_id=self.source_id,
            run_id=self.run_id,
            source_record_id=record.job_id,
            source_url=record.source_url,
            payload={"revision": self.raw_counter, "job_id": record.job_id},
        )
        return self.database.upsert_job(record, raw_id)

    def _row(self):
        with self.database.connect() as connection:
            return dict(
                connection.execute(
                    "SELECT * FROM jobs WHERE source=? AND job_id=?",
                    ("boss_zhipin_synthetic", "job-001"),
                ).fetchone()
            )

    def test_full_jd_cannot_be_downgraded_by_list_only(self) -> None:
        original = make_record()
        self._upsert(original)
        self._upsert(
            make_record(job_description=None, detail_status="list_only", company_name=None)
        )
        row = self._row()
        self.assertEqual(row["detail_status"], "full_jd")
        self.assertEqual(row["job_description"], original.job_description)

    def test_list_only_is_upgraded_by_full_jd(self) -> None:
        self._upsert(make_record(job_description=None, detail_status="list_only"))
        self._upsert(make_record(job_description="新的完整合成 JD", detail_status="full_jd"))
        row = self._row()
        self.assertEqual(row["detail_status"], "full_jd")
        self.assertEqual(row["job_description"], "新的完整合成 JD")

    def test_empty_fields_do_not_replace_nonempty_values_and_zero_is_not_empty(self) -> None:
        self._upsert(make_record())
        self._upsert(
            make_record(
                company_name="   ",
                city=None,
                education="",
                salary_min=0,
                salary_max=0,
                job_description=None,
                detail_status="list_only",
            )
        )
        row = self._row()
        self.assertEqual(row["company_name"], "示例公司")
        self.assertEqual(row["city"], "上海")
        self.assertEqual(row["education"], "本科")
        self.assertEqual(row["salary_min"], 0)
        self.assertEqual(row["salary_max"], 0)

    def test_new_full_jd_can_update_old_full_jd(self) -> None:
        self._upsert(make_record(job_description="旧的完整合成 JD"))
        self._upsert(make_record(job_description="更新后的完整合成 JD"))
        self.assertEqual(self._row()["job_description"], "更新后的完整合成 JD")

    def test_identical_import_remains_idempotent(self) -> None:
        self.assertTrue(self._upsert(make_record()))
        self.assertFalse(self._upsert(make_record()))
        self.assertEqual(self.database.counts()["jobs"], 1)
        self.assertEqual(self.database.counts()["raw_jobs"], 2)

    def test_classification_conflict_is_reported_without_overwrite(self) -> None:
        self._upsert(make_record(occupation_category="软件开发"))
        with self.assertRaises(JobClassificationConflictError):
            self._upsert(make_record(occupation_category="教育"))
        self.assertEqual(self._row()["occupation_category"], "软件开发")


class StageE1PreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.list_path = self.root / "jobs.json"
        self.detail_path = self.root / "details.json"
        self._write_valid_files()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_valid_files(self) -> None:
        self.list_path.write_text(
            json.dumps(
                {
                    "keyword": "Python 开发",
                    "city": "上海",
                    "jobs": [
                        {
                            "job_id": "one",
                            "title": "合成岗位一",
                            "boss_name": "合成公司",
                            "job_link": "https://example.invalid/job/one",
                            "location": "上海·浦东",
                            "salary": "10-15K",
                            "tags": "1-3年 | 本科",
                            "security_id": "redacted-test-value",
                        },
                        {
                            "job_id": "two",
                            "title": "合成岗位二",
                            "boss_name": "合成公司",
                            "job_link": "https://example.invalid/job/two",
                            "location": "上海·徐汇",
                            "salary": "15-20K",
                            "tags": "经验不限 | 大专",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.detail_path.write_text(
            json.dumps(
                [
                    {
                        "job_id": "one",
                        "jd": "这是用于离线测试的合成岗位描述。" * 12,
                        "skill_tags": ["Python"],
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def _validate(self):
        return validate_boss_json(
            self.list_path,
            self.detail_path,
            expected_keyword="Python 开发",
            expected_city="上海",
            occupation_category="软件开发",
            planned_detail_count=2,
        )

    def test_preflight_reports_lengths_completeness_and_detail_difference(self) -> None:
        report = self._validate()
        self.assertTrue(report["valid"])
        self.assertEqual(report["list"]["record_count"], 2)
        self.assertEqual(report["details"]["full_jd"], 1)
        self.assertEqual(report["details"]["list_only"], 1)
        self.assertGreaterEqual(report["details"]["jd_length"]["minimum"], 120)
        self.assertEqual(report["detail_audit"]["planned_detail_job_ids"], ["one", "two"])
        self.assertEqual(report["detail_audit"]["returned_detail_job_ids"], ["one"])
        self.assertEqual(report["detail_audit"]["missing_planned_detail_job_ids"], ["two"])
        self.assertIsNone(report["detail_audit"]["attempted_count"])

    def test_sensitive_values_are_redacted(self) -> None:
        report = self._validate()
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertEqual(report["sensitive"]["context_key_counts"]["security_id"], 1)
        self.assertTrue(report["sensitive"]["values_redacted"])
        self.assertNotIn("redacted-test-value", serialized)
        self.assertNotIn("这是用于离线测试", serialized)

    def test_duplicate_ids_are_structural_errors(self) -> None:
        payload = json.loads(self.list_path.read_text(encoding="utf-8"))
        payload["jobs"].append(dict(payload["jobs"][0]))
        self.list_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        report = self._validate()
        self.assertFalse(report["valid"])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            require_valid_preflight(report)

    def test_orphan_details_are_structural_errors(self) -> None:
        self.detail_path.write_text(
            json.dumps([{"job_id": "orphan", "jd": "合成描述" * 50}], ensure_ascii=False),
            encoding="utf-8",
        )
        report = self._validate()
        self.assertFalse(report["valid"])
        self.assertEqual(report["details"]["orphan_detail_count"], 1)

    def test_validate_only_does_not_create_database(self) -> None:
        database = self.root / "must-not-exist.db"
        result = main(
            [
                "boss-adapt",
                "--list",
                str(self.list_path),
                "--details",
                str(self.detail_path),
                "--input-kind",
                "synthetic",
                "--occupation",
                "软件开发",
                "--planned-details",
                "2",
                "--validate-only",
                "--database",
                str(database),
            ]
        )
        self.assertEqual(result, 0)
        self.assertFalse(database.exists())

    def test_platform_preflight_reaches_file_validation(self) -> None:
        missing = self.root / "missing.json"
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            main(
                [
                    "boss-adapt",
                    "--list",
                    str(missing),
                    "--input-kind",
                    "platform",
                    "--occupation",
                    "软件开发",
                    "--validate-only",
                ]
            )


class StageE1MigrationRehearsalTests(unittest.TestCase):
    @unittest.skipUnless(
        (ROOT / "data" / "jobinsight.db").is_file(),
        "需要本地正式岗位库 data/jobinsight.db",
    )
    def test_formal_database_migrates_only_in_temporary_copy(self) -> None:
        formal = ROOT / "data" / "jobinsight.db"
        before = (formal.stat().st_size, formal.stat().st_mtime_ns)
        report = rehearse_schema_migration(formal)
        after = (formal.stat().st_size, formal.stat().st_mtime_ns)
        self.assertTrue(report["success"])
        self.assertFalse(report["source_database_modified"])
        self.assertTrue(report["temporary_copy_cleaned"])
        self.assertEqual(report["before_counts"], report["after_counts"])
        self.assertEqual(before, after)

    def test_failed_rehearsal_does_not_change_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            invalid = Path(temporary) / "invalid.db"
            invalid.write_bytes(b"not a sqlite database")
            before = invalid.read_bytes()
            report = rehearse_schema_migration(invalid)
            self.assertFalse(report["success"])
            self.assertFalse(report["source_database_modified"])
            self.assertEqual(invalid.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()

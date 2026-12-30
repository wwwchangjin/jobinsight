from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.cli import main  # noqa: E402
from jobinsight.collectors.boss_automation import (  # noqa: E402
    BossExecutionSettings,
    discover_batch_manifests,
    run_boss_batch,
)
from jobinsight.collectors.boss_tasks import (  # noqa: E402
    BossTaskManifest,
    load_manifest,
)
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector  # noqa: E402
from jobinsight.config import get_source_policy  # noqa: E402
from jobinsight.db import Database  # noqa: E402


def _manifest_payload(*, task_id: str = "202611-test-python", status: str = "planned"):
    return BossTaskManifest(
        task_id=task_id,
        keyword="Python 开发",
        occupation_category="软件开发",
        city="上海",
        pages=1,
        max_details=1,
        created_at="2026-11-13T00:00:00+08:00",
        collector_version="2.4.0",
        list_output="jobs.json",
        detail_output="details.json",
        task_status=status,
    ).as_dict()


def _create_task(root: Path, *, name: str = "task", status: str = "planned") -> Path:
    directory = root / "202611" / name
    directory.mkdir(parents=True)
    manifest = directory / "manifest.json"
    manifest.write_text(
        json.dumps(
            _manifest_payload(task_id=f"202611-{name}", status=status),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return manifest


def _write_valid_outputs(manifest_path: Path, *, description: str | None = None) -> None:
    directory = manifest_path.parent
    (directory / "jobs.json").write_text(
        json.dumps(
            {
                "keyword": "Python 开发",
                "city": "上海",
                "jobs": [
                    {
                        "job_id": "e2-job-001",
                        "title": "离线合成 Python 岗位",
                        "company_name": "离线合成公司",
                        "location": "上海·测试区",
                        "salary": "10-15K",
                        "tags": "1-3年 | 本科",
                        "job_link": "https://example.invalid/e2-job-001",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    if description is not None:
        (directory / "details.json").write_text(
            json.dumps(
                [
                    {
                        "job_id": "e2-job-001",
                        "company": "离线合成公司",
                        "jd": description,
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )


def _successful_runner(command, **_kwargs):
    output = Path(command[command.index("--output") + 1])
    manifest = output.parent / "manifest.json"
    _write_valid_outputs(manifest, description="离线合成完整 JD。" * 20)
    return SimpleNamespace(returncode=0, stdout="", stderr="")


class StageE2PolicyBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_pending_license_does_not_block_mocked_live_execution(self) -> None:
        manifest = _create_task(self.root)
        policy = get_source_policy("boss_zhipin")
        self.assertEqual(policy.license_status, "pending")
        with patch(
            "jobinsight.collectors.boss_automation.subprocess.run",
            side_effect=_successful_runner,
        ) as mocked:
            result = main(["boss-live", "--manifest", str(manifest), "--execute"])
        self.assertEqual(result, 0)
        self.assertEqual(mocked.call_count, 1)
        self.assertTrue((manifest.parent / "jobs.json").is_file())
        self.assertEqual(load_manifest(manifest).task_status, "success")

    def test_platform_adapt_reaches_preflight_without_database_write(self) -> None:
        manifest = _create_task(self.root)
        _write_valid_outputs(manifest, description="合成预检 JD。" * 20)
        database = self.root / "must-not-exist.db"
        result = main(
            [
                "boss-adapt",
                "--manifest",
                str(manifest),
                "--input-kind",
                "platform",
                "--validate-only",
                "--database",
                str(database),
            ]
        )
        self.assertEqual(result, 0)
        self.assertFalse(database.exists())

    def test_platform_adapt_imports_with_pending_metadata_and_restrictions(self) -> None:
        manifest = _create_task(self.root)
        _write_valid_outputs(manifest, description="合成平台适配 JD。" * 20)
        database = self.root / "platform-adapt.db"
        result = main(
            [
                "boss-adapt",
                "--manifest",
                str(manifest),
                "--input-kind",
                "platform",
                "--database",
                str(database),
            ]
        )
        self.assertEqual(result, 0)
        with Database(database).connect() as connection:
            source = connection.execute(
                "SELECT * FROM data_sources WHERE name='boss_zhipin'"
            ).fetchone()
            jobs = connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        self.assertEqual(jobs, 1)
        self.assertEqual(source["license_status"], "pending")
        self.assertEqual(source["llm_processing_allowed"], 1)
        self.assertEqual(source["display_allowed"], 1)

    def test_source_metadata_and_downstream_restrictions_are_independent(self) -> None:
        policy = get_source_policy("boss_zhipin")
        settings = BossExecutionSettings.load()
        self.assertEqual(policy.license_status, "pending")
        self.assertFalse(policy.collection_allowed)
        self.assertTrue(policy.llm_processing_allowed)
        self.assertTrue(policy.display_allowed)
        self.assertEqual(policy.dataset_type, "real_pending_authorization")
        self.assertTrue(settings.local_execution_enabled)
        self.assertTrue(settings.existing_json_processing_enabled)

    def test_existing_outputs_are_never_overwritten_by_live_execution(self) -> None:
        manifest = _create_task(self.root)
        _write_valid_outputs(manifest, description="保留内容" * 30)
        before = (manifest.parent / "jobs.json").read_bytes()
        with patch("jobinsight.collectors.boss_automation.subprocess.run") as mocked:
            with self.assertRaises(FileExistsError):
                main(["boss-live", "--manifest", str(manifest), "--execute"])
        mocked.assert_not_called()
        self.assertEqual((manifest.parent / "jobs.json").read_bytes(), before)


class StageE2BatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = self.root / "batch.db"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "boss" / "202611").is_dir(),
        "需要本地 BOSS 批次数据",
    )
    def test_all_sixteen_manifests_load_and_existing_real_json_validates(self) -> None:
        manifests = discover_batch_manifests("202611")
        self.assertEqual(len(manifests), 16)
        report = run_boss_batch(
            batch_id="202611",
            database_path=self.database,
            validate_only=True,
        )
        self.assertTrue(report["success"])
        self.assertEqual(report["counts"].get("validated"), 16)
        self.assertEqual(report["counts"].get("skipped", 0), 0)
        validated = next(
            task for task in report["tasks"] if "python" in task["task_id"].casefold()
        )
        self.assertEqual(validated["status"], "validated")
        self.assertEqual(validated["quality"]["list"]["record_count"], 15)
        self.assertEqual(validated["quality"]["details"]["full_jd"], 5)
        self.assertEqual(validated["quality"]["details"]["jd_length"]["mean"], 868.8)
        self.assertFalse(self.database.exists())

    def test_interrupted_task_requires_explicit_resume(self) -> None:
        _create_task(self.root, status="failed")
        runner = Mock(side_effect=_successful_runner)
        report = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            runner=runner,
        )
        self.assertEqual(report["tasks"][0]["action"], "resume_required")
        runner.assert_not_called()

    def test_resume_runs_task_then_validates_and_imports(self) -> None:
        manifest = _create_task(self.root, status="failed")
        runner = Mock(side_effect=_successful_runner)
        report = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            resume=True,
            runner=runner,
        )
        self.assertTrue(report["success"])
        self.assertEqual(report["tasks"][0]["status"], "imported")
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(Database(self.database).counts()["jobs"], 1)
        self.assertEqual(load_manifest(manifest).task_status, "success")

    def test_repeated_import_is_idempotent_and_creates_backup(self) -> None:
        manifest = _create_task(self.root)
        _write_valid_outputs(manifest, description="离线完整 JD。" * 30)
        first = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            import_only=True,
        )
        second = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            import_only=True,
        )
        self.assertTrue(first["success"])
        self.assertTrue(second["success"])
        self.assertEqual(second["tasks"][0]["import_summary"]["jobs_inserted"], 0)
        self.assertEqual(second["tasks"][0]["import_summary"]["duplicates"], 1)
        self.assertEqual(Database(self.database).counts()["jobs"], 1)
        self.assertTrue(second["database_preparation"]["backup_created"])
        self.assertTrue(Path(second["database_preparation"]["backup_path"]).is_file())

    def test_invalid_json_prevents_database_preparation_and_import(self) -> None:
        manifest = _create_task(self.root)
        (manifest.parent / "jobs.json").write_text("{invalid", encoding="utf-8")
        report = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            import_only=True,
        )
        self.assertFalse(report["success"])
        self.assertEqual(report["tasks"][0]["status"], "failed")
        self.assertFalse(self.database.exists())

    def test_classification_conflict_is_reported_without_overwrite(self) -> None:
        manifest = _create_task(self.root)
        _write_valid_outputs(manifest, description="离线完整 JD。" * 30)
        first = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            import_only=True,
        )
        self.assertTrue(first["success"])
        with Database(self.database).connect() as connection:
            connection.execute(
                "UPDATE jobs SET occupation_category='教育' WHERE job_id='e2-job-001'"
            )
        second = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            import_only=True,
        )
        self.assertFalse(second["success"])
        self.assertEqual(
            second["tasks"][0]["error_type"], "JobClassificationConflictError"
        )
        with Database(self.database).connect() as connection:
            category = connection.execute(
                "SELECT occupation_category FROM jobs WHERE job_id='e2-job-001'"
            ).fetchone()[0]
        self.assertEqual(category, "教育")

    def test_access_restriction_halts_later_online_tasks_without_bypass(self) -> None:
        _create_task(self.root, name="a")
        _create_task(self.root, name="b")
        runner = Mock(
            return_value=SimpleNamespace(
                returncode=1,
                stdout="HTTP 429: 访问过于频繁，需要验证码",
                stderr="",
            )
        )
        report = run_boss_batch(
            batch_id="202611",
            root=self.root,
            database_path=self.database,
            resume=True,
            runner=runner,
        )
        self.assertFalse(report["success"])
        self.assertTrue(report["online_halted"])
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(
            report["tasks"][0]["error_type"], "BossAccessRestrictionError"
        )
        self.assertEqual(
            report["tasks"][1]["action"],
            "online_halted_after_access_restriction",
        )

    @unittest.skipUnless(
        (ROOT / "data" / "raw" / "boss" / "202611" / "shanghai_python" / "manifest.json").is_file(),
        "需要本地 BOSS 批次数据",
    )
    def test_upstream_legacy_boss_name_is_mapped_as_brand_company(self) -> None:
        manifest = ROOT / "data" / "raw" / "boss" / "202611" / "shanghai_python" / "manifest.json"
        collector = BossZhipinJSONCollector(
            manifest.parent / "jobs.json",
            manifest.parent / "details.json",
            policy=get_source_policy("boss_zhipin"),
            occupation_category="软件开发",
            search_keyword="Python 开发",
        )
        page = collector.request_page(1)
        list_only = next(row for row in page.records if row["detail"] is None)
        normalized = collector.normalize(list_only)
        self.assertIsNotNone(normalized.company_name)
        self.assertNotIn("securityId", normalized.source_url)
        self.assertNotIn("lid=", normalized.source_url)


if __name__ == "__main__":
    unittest.main()

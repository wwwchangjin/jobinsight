from __future__ import annotations

import argparse
import contextlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.cli import EMBEDDED_SCRIPT, build_live_command, main  # noqa: E402
from jobinsight.collectors.base import CollectorError  # noqa: E402
from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector  # noqa: E402
from jobinsight.config import get_database_path, get_source_policy  # noqa: E402
from jobinsight.db import Database, SCHEMA_SQL  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402


FIXTURES = ROOT / "tests" / "fixtures"


class BossIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = Database(self.root / "integration.db")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _collector(self) -> BossZhipinJSONCollector:
        return BossZhipinJSONCollector(
            FIXTURES / "boss_jobs_synthetic.json",
            FIXTURES / "boss_details_synthetic.json",
        )

    def test_list_and_details_join_by_job_id(self) -> None:
        collector = self._collector()
        page = collector.request_page(1)
        self.assertEqual(len(page.records), 2)
        by_id = {row["job_id"]: row for row in page.records}
        self.assertIsNotNone(by_id["synthetic-boss-001"]["detail"])
        self.assertIsNone(by_id["synthetic-boss-002"]["detail"])

    def test_mapping_distinguishes_full_jd_from_list_only(self) -> None:
        collector = self._collector()
        page = collector.request_page(1)
        jobs = {collector.normalize(row).job_id: collector.normalize(row) for row in page.records}
        self.assertEqual(jobs["synthetic-boss-001"].detail_status, "full_jd")
        self.assertEqual(jobs["synthetic-boss-002"].detail_status, "list_only")
        self.assertIsNotNone(jobs["synthetic-boss-001"].job_description)
        self.assertIsNone(jobs["synthetic-boss-002"].job_description)
        self.assertEqual(jobs["synthetic-boss-001"].salary_min, 12000)
        self.assertEqual(jobs["synthetic-boss-001"].salary_period, "month")
        self.assertEqual(jobs["synthetic-boss-001"].education, "本科")

    def test_synthetic_end_to_end_reuses_sqlite_pipeline(self) -> None:
        summary = run_collection(self._collector(), self.database)
        self.assertEqual(summary.status, "success")
        self.assertEqual(summary.items_fetched, 2)
        self.assertEqual(summary.raw_inserted, 2)
        self.assertEqual(summary.jobs_inserted, 2)
        with self.database.connect() as connection:
            statuses = dict(connection.execute("SELECT job_id, detail_status FROM jobs"))
            source = connection.execute("SELECT * FROM data_sources").fetchone()
            run = connection.execute("SELECT * FROM collection_runs").fetchone()
        self.assertEqual(statuses["synthetic-boss-001"], "full_jd")
        self.assertEqual(statuses["synthetic-boss-002"], "list_only")
        self.assertEqual(source["name"], "boss_zhipin_synthetic")
        self.assertEqual(run["status"], "success")

    def test_second_adaptation_is_idempotent(self) -> None:
        first = run_collection(self._collector(), self.database)
        second = run_collection(self._collector(), self.database)
        self.assertEqual(first.jobs_inserted, 2)
        self.assertEqual(second.jobs_inserted, 0)
        self.assertEqual(second.duplicates, 2)
        self.assertEqual(self.database.counts()["jobs"], 2)

    def test_orphan_detail_fails_and_records_failed_run(self) -> None:
        details = self.root / "details.json"
        details.write_text(json.dumps([{"job_id": "orphan", "jd": "synthetic"}]), encoding="utf-8")
        collector = BossZhipinJSONCollector(FIXTURES / "boss_jobs_synthetic.json", details)
        with self.assertRaises(CollectorError):
            run_collection(collector, self.database)
        with self.database.connect() as connection:
            run = connection.execute("SELECT status, error_message FROM collection_runs").fetchone()
        self.assertEqual(run["status"], "failed")
        self.assertIn("no matching list job_id", run["error_message"])

    def test_platform_json_adapter_preserves_pending_policy_metadata(self) -> None:
        policy = get_source_policy("boss_zhipin")
        collector = BossZhipinJSONCollector(self.root / "does-not-exist.json", policy=policy)
        with self.assertRaises(CollectorError):
            run_collection(collector, self.database)
        with self.database.connect() as connection:
            source = connection.execute(
                "SELECT * FROM data_sources WHERE name='boss_zhipin'"
            ).fetchone()
            run = connection.execute("SELECT status FROM collection_runs").fetchone()
        self.assertEqual(source["license_status"], "pending")
        self.assertEqual(source["llm_processing_allowed"], 1)
        self.assertEqual(source["display_allowed"], 1)
        self.assertEqual(run["status"], "failed")

    def test_existing_database_is_migrated_with_detail_status(self) -> None:
        old_schema = SCHEMA_SQL.replace(
            "    detail_status TEXT NOT NULL DEFAULT 'list_only' CHECK (\n"
            "        detail_status IN ('full_jd', 'list_only')\n"
            "    ),\n",
            "",
        )
        with contextlib.closing(sqlite3.connect(self.database.path)) as connection:
            with connection:
                connection.executescript(old_schema)
        self.database.initialize()
        with self.database.connect() as connection:
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(jobs)")}
        self.assertIn("detail_status", columns)

    def test_embedded_collector_license_and_entry_are_preserved(self) -> None:
        embedded_root = ROOT / "collectors" / "boss-zhipin-scraper"
        self.assertTrue((embedded_root / "LICENSE").is_file())
        self.assertIn("MIT License", (embedded_root / "LICENSE").read_text(encoding="utf-8"))
        self.assertTrue(EMBEDDED_SCRIPT.is_file())

    def test_live_command_uses_current_python_and_embedded_copy(self) -> None:
        args = argparse.Namespace(
            manifest=None,
            keyword="Python 开发",
            city="测试市",
            pages=1,
            output=self.root / "jobs.json",
            detail_output=self.root / "details.json",
            detail=False,
            max_details=None,
        )
        command = build_live_command(args)
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(Path(command[1]), EMBEDDED_SCRIPT)
        self.assertIn("--no-detail", command)
        self.assertIn("Python 开发", command)

    def test_cli_refuses_synthetic_fixture_in_formal_database(self) -> None:
        with self.assertRaises(ValueError):
            main([
                "boss-adapt",
                "--list", str(FIXTURES / "boss_jobs_synthetic.json"),
                "--database", str(get_database_path(synthetic=False)),
            ])


if __name__ == "__main__":
    unittest.main()

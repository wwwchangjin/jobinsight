from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.collectors.importer import AuthorizedFileCollector
from jobinsight.db import Database
from jobinsight.pipeline import run_collection
from jobinsight.policy import LicenseError


class DatabaseAndImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = Database(self.root / "test.db")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_input(self) -> Path:
        path = self.root / "jobs.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "job_id": "authorized-1",
                        "source_url": "https://data.example.test/jobs/1",
                        "company_name": "示例制造企业",
                        "job_title": "供应链计划员",
                        "industry": "制造业",
                        "occupation_category": "物流供应链",
                        "city": "苏州",
                        "salary_raw": "8千-1.2万/月",
                        "job_description": "负责生产计划与物料协调。",
                        "published_at": "2026-10-01",
                    }
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return path

    def _collector(self, status: str = "confirmed") -> AuthorizedFileCollector:
        return AuthorizedFileCollector(
            self._write_input(),
            source_name="authorized_test",
            source_url="https://data.example.test/",
            license_name="Test authorization",
            license_url="https://data.example.test/license",
            license_status=status,
        )

    def test_schema_and_sqlite_insert(self) -> None:
        summary = run_collection(self._collector(), self.database)
        self.assertEqual(summary.items_fetched, 1)
        self.assertEqual(summary.jobs_inserted, 1)
        self.assertEqual(self.database.counts()["jobs"], 1)
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM jobs").fetchone()
            self.assertEqual(row["industry"], "制造业")
            self.assertEqual(row["occupation_category"], "物流供应链")
            self.assertEqual(row["salary_min"], 8000)
            self.assertEqual(row["salary_max"], 12000)
            self.assertEqual(row["salary_period"], "month")
            tables = {
                item[0]
                for item in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            self.assertTrue({"raw_jobs", "jobs", "data_sources", "collection_runs"} <= tables)

    def test_duplicate_import_is_idempotent(self) -> None:
        first = run_collection(self._collector(), self.database)
        second = run_collection(self._collector(), self.database)
        self.assertEqual(first.jobs_inserted, 1)
        self.assertEqual(second.jobs_inserted, 0)
        self.assertEqual(second.duplicates, 1)
        counts = self.database.counts()
        self.assertEqual(counts["jobs"], 1)
        self.assertEqual(counts["raw_jobs"], 1)
        self.assertEqual(counts["collection_runs"], 2)

    def test_missing_fields_are_stored_not_invented(self) -> None:
        path = self.root / "missing.json"
        path.write_text(json.dumps([{"job_id": "m-1", "job_title": "设计助理"}]), encoding="utf-8")
        collector = AuthorizedFileCollector(
            path,
            source_name="missing_test",
            source_url="https://data.example.test/missing",
            license_name="Authorized",
            license_url="https://data.example.test/license",
        )
        run_collection(collector, self.database)
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE job_id='m-1'").fetchone()
            self.assertIsNone(row["salary_min"])
            self.assertIsNone(row["education"])
            self.assertIn("company_name", json.loads(row["missing_fields_json"]))

    def test_pending_license_is_blocked_before_read(self) -> None:
        collector = self._collector(status="pending")
        with self.assertRaises(LicenseError):
            run_collection(collector, self.database)
        self.assertFalse((self.root / "test.db").exists())


if __name__ == "__main__":
    unittest.main()


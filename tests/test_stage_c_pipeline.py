from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector  # noqa: E402
from jobinsight.config import get_source_policy  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.llm import JobExtractor  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402
from jobinsight.services import LLMProcessingPolicyError, run_pending_extractions  # noqa: E402
from scripts.build_stage_c_demo import SyntheticFixtureClient  # noqa: E402


class StageCPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Database(Path(self.temporary.name) / "stage_c.db")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _load_synthetic_jobs(self) -> None:
        run_collection(
            BossZhipinJSONCollector(
                ROOT / "data" / "synthetic" / "stage_c_boss_jobs.json",
                ROOT / "data" / "synthetic" / "stage_c_boss_details.json",
            ),
            self.database,
        )

    def test_native_json_to_sqlite_to_extractions_is_idempotent(self) -> None:
        self._load_synthetic_jobs()
        extractor = JobExtractor(SyntheticFixtureClient())
        first = run_pending_extractions(
            self.database,
            extractor,
            source="boss_zhipin_synthetic",
            model_requested="synthetic-fixture-model",
            prompt_version="stage_c_test",
        )
        second = run_pending_extractions(
            self.database,
            extractor,
            source="boss_zhipin_synthetic",
            model_requested="synthetic-fixture-model",
            prompt_version="stage_c_test",
        )
        self.assertEqual(first.succeeded, 8)
        self.assertEqual(first.failed, 0)
        self.assertEqual(second.succeeded, 0)
        self.assertEqual(second.skipped_success, 8)
        with self.database.connect() as connection:
            jobs = connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            extractions = connection.execute(
                "SELECT COUNT(*) FROM job_extractions WHERE status='success'"
            ).fetchone()[0]
        self.assertEqual(jobs, 8)
        self.assertEqual(extractions, 8)

    def test_list_only_job_is_not_sent_to_extractor(self) -> None:
        run_collection(
            BossZhipinJSONCollector(
                ROOT / "tests" / "fixtures" / "boss_jobs_synthetic.json",
                ROOT / "tests" / "fixtures" / "boss_details_synthetic.json",
            ),
            self.database,
        )
        summary = run_pending_extractions(
            self.database,
            JobExtractor(SyntheticFixtureClient()),
            source="boss_zhipin_synthetic",
            model_requested="synthetic-fixture-model",
            prompt_version="stage_c_list_only",
        )
        self.assertEqual(summary.eligible, 1)
        self.assertEqual(summary.succeeded, 0)  # Title is absent from the 8-item fixture.
        self.assertEqual(summary.failed, 1)
        with self.database.connect() as connection:
            rows = connection.execute("SELECT job_id FROM job_extractions").fetchall()
        self.assertEqual([row["job_id"] for row in rows], ["synthetic-boss-001"])

    def test_llm_processing_gate_is_independent_from_license_metadata(self) -> None:
        self.database.initialize()
        restricted = replace(
            get_source_policy("boss_zhipin"),
            name="boss_zhipin_restricted_test",
            llm_processing_allowed=False,
        )
        self.database.register_source(restricted)
        with self.assertRaisesRegex(LLMProcessingPolicyError, "not authorized"):
            run_pending_extractions(
                self.database,
                JobExtractor(SyntheticFixtureClient()),
                source="boss_zhipin_restricted_test",
                model_requested="deepseek-chat",
            )

    def test_boss_llm_scope_does_not_enable_display(self) -> None:
        policy = get_source_policy("boss_zhipin")
        self.assertEqual(policy.license_status, "pending")
        self.assertFalse(policy.collection_allowed)
        self.assertTrue(policy.llm_processing_allowed)
        self.assertTrue(policy.display_allowed)

    def test_schema_keeps_extractions_separate_from_jobs(self) -> None:
        self._load_synthetic_jobs()
        with self.database.connect() as connection:
            job_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(jobs)")
            }
            extraction_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(job_extractions)")
            }
        self.assertNotIn("professional_skills_json", job_columns)
        self.assertIn("professional_skills_json", extraction_columns)
        self.assertIn("model_requested", extraction_columns)
        self.assertIn("error_message", extraction_columns)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.api.app import _resolve_database_path, create_app  # noqa: E402
from jobinsight.config import get_database_path, get_source_policy  # noqa: E402
from jobinsight.services.skill_normalization_service import run_skill_normalization  # noqa: E402
from jobinsight.skills import SkillNormalizer  # noqa: E402


REAL_DB = ROOT / "data" / "stage_e2_import_test.db"
CLEANED = ROOT / "data" / "processed" / "boss" / "202611" / "cleaned_jds.jsonl"


class SkillNormalizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.normalizer = SkillNormalizer()

    def test_case_and_reliable_spelling_aliases(self) -> None:
        self.assertEqual(self.normalizer.normalize("JAVA", "professional").normalized_skill, "Java")
        self.assertEqual(self.normalizer.normalize("java", "professional").normalized_skill, "Java")
        self.assertEqual(self.normalizer.normalize("SoldWorks", "professional").normalized_skill, "SolidWorks")
        self.assertEqual(self.normalizer.normalize("Ilustrator", "professional").normalized_skill, "Illustrator")

    def test_ambiguous_and_distinct_technologies_are_protected(self) -> None:
        ai = self.normalizer.normalize("AI", "professional")
        self.assertEqual(ai.normalized_skill, "AI")
        self.assertEqual(ai.quality_status, "needs_review")
        self.assertNotEqual(
            self.normalizer.normalize("Java", "professional").normalized_skill,
            self.normalizer.normalize("JavaScript", "professional").normalized_skill,
        )
        self.assertNotEqual(
            self.normalizer.normalize("Python", "professional").normalized_skill,
            self.normalizer.normalize("FastAPI", "professional").normalized_skill,
        )

    def test_duty_noise_and_soft_skill_reclassification(self) -> None:
        duty = self.normalizer.normalize("负责公司日常业务运营", "professional")
        self.assertEqual(duty.quality_status, "filtered")
        self.assertEqual(
            self.normalizer.normalize("亲和力强", "soft").quality_status,
            "filtered",
        )
        communication = self.normalizer.normalize("沟通能力", "professional")
        self.assertEqual(communication.skill_type, "soft")
        self.assertIn("reclassified_from_professional", communication.normalization_reason)


@unittest.skipUnless(
    REAL_DB.is_file() and CLEANED.is_file(),
    "需要本地阶段 F3 数据库与清洗结果",
)
class StageF3PersistenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temporary.name) / "f3.db"
        shutil.copy2(REAL_DB, self.db_path)
        self.machine = Path(self.temporary.name) / "quality.json"
        self.markdown = Path(self.temporary.name) / "quality.md"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _run(self) -> dict:
        return run_skill_normalization(
            self.db_path,
            CLEANED,
            expected_count=74,
            incremental=True,
            machine_report_path=self.machine,
            markdown_report_path=self.markdown,
        )

    def test_traceability_scope_version_isolation_and_original_protection(self) -> None:
        report = self._run()
        self.assertEqual(report["input"], {"extractions": 74, "cleaned_jds": 74})
        self.assertTrue(all(report["data_protection"].values()))
        self.assertEqual(report["deepseek_calls"], 0)
        with closing(sqlite3.connect(self.db_path)) as connection:
            scope = connection.execute(
                "SELECT DISTINCT source, prompt_version, normalization_version "
                "FROM normalized_skills"
            ).fetchall()
            self.assertEqual(scope, [("boss_zhipin", "stage_f2_real_v2", "stage_f3_rules_v1")])
            traced = connection.execute(
                "SELECT COUNT(*) FROM normalized_skills "
                "WHERE extraction_id IS NOT NULL AND original_skill<>'' "
                "AND normalization_reason<>''"
            ).fetchone()[0]
            total = connection.execute("SELECT COUNT(*) FROM normalized_skills").fetchone()[0]
            self.assertEqual(traced, total)
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM normalized_skills WHERE source LIKE '%synthetic%'"
                ).fetchone()[0],
                0,
            )

    def test_rerun_is_logically_idempotent_and_job_frequency_deduplicates(self) -> None:
        first = self._run()
        with closing(sqlite3.connect(self.db_path)) as connection:
            first_rows = connection.execute(
                "SELECT source,job_id,original_skill,normalized_skill,skill_type,"
                "skill_category,quality_status,normalization_reason "
                "FROM normalized_skills ORDER BY source,job_id,original_skill_type,original_skill"
            ).fetchall()
        second = self._run()
        with closing(sqlite3.connect(self.db_path)) as connection:
            second_rows = connection.execute(
                "SELECT source,job_id,original_skill,normalized_skill,skill_type,"
                "skill_category,quality_status,normalization_reason "
                "FROM normalized_skills ORDER BY source,job_id,original_skill_type,original_skill"
            ).fetchall()
        self.assertEqual(first_rows, second_rows)
        self.assertEqual(first["output"], second["output"])
        for occupation in second["top_skills_by_occupation"].values():
            self.assertTrue(all(item["job_count"] <= occupation["sample_size"] for item in occupation["items"]))


@unittest.skipUnless(
    REAL_DB.is_file(),
    "需要本地真实岗位库 data/stage_e2_import_test.db",
)
class RealDatabaseAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(create_app(REAL_DB))
        with closing(sqlite3.connect(REAL_DB)) as db:
            cls.extracted = db.execute(
                "SELECT COUNT(DISTINCT job_id) FROM job_extractions WHERE source='boss_zhipin' "
                "AND prompt_version='stage_f2_real_v2' AND status='success'"
            ).fetchone()[0]
            cls.totals = db.execute(
                "SELECT COUNT(*), SUM(detail_status='full_jd'), SUM(detail_status='list_only'), "
                "COUNT(DISTINCT occupation_category) FROM jobs j JOIN data_sources ds "
                "ON ds.name=j.source WHERE ds.display_allowed=1"
            ).fetchone()
            cls.types = {row[0] for row in db.execute(
                "SELECT DISTINCT dataset_type FROM data_sources WHERE display_allowed=1"
            )}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.close()

    def test_default_path_and_missing_database_error(self) -> None:
        self.assertEqual(get_database_path().resolve(), REAL_DB.resolve())
        with self.assertRaisesRegex(FileNotFoundError, "does not exist"):
            _resolve_database_path(ROOT / "data" / "definitely_missing_f3.db")
        self.assertFalse((ROOT / "data" / "definitely_missing_f3.db").exists())

    def test_policy_enables_only_requested_local_display_capability(self) -> None:
        boss = get_source_policy("boss_zhipin")
        self.assertTrue(boss.display_allowed)
        self.assertTrue(boss.llm_processing_allowed)
        self.assertFalse(boss.collection_allowed)
        self.assertEqual(boss.license_status, "pending")
        self.assertEqual(boss.dataset_type, "real_pending_authorization")
        other = get_source_policy("gugudata_recruitment_demo")
        self.assertTrue(other.display_allowed)
        self.assertFalse(other.llm_processing_allowed)

    def test_real_overview_health_and_skill_denominator(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertIn("real_pending_authorization", self.types)
        self.assertEqual(health.json()["dataset_type"], "mixed" if len(self.types) > 1 else "real_pending_authorization")
        self.assertTrue(health.json()["database"].endswith("stage_e2_import_test.db"))
        overview = self.client.get("/api/analytics/overview").json()["data"]
        self.assertEqual(
            (overview["total_jobs"], overview["full_jd"], overview["list_only"], overview["occupation_count"]),
            self.totals,
        )
        skills = self.client.get("/api/analytics/skills", params={"limit": 100}).json()
        self.assertGreaterEqual(self.extracted, 74)
        self.assertLessEqual(self.extracted, self.totals[1])
        self.assertEqual(skills["sample_size"], self.extracted)
        self.assertTrue(all(item["sample_size"] == self.extracted for item in skills["data"]))
        coverage = self.client.get("/api/analytics/skill-coverage").json()["data"]
        self.assertEqual((coverage["total_jobs"], coverage["full_jd"], coverage["normalized_jobs"]), (self.totals[0], self.totals[1], self.extracted))

    def test_source_filter_with_full_description(self) -> None:
        with closing(sqlite3.connect(REAL_DB)) as db:
            for origin, source in [("boss", "boss_zhipin"), ("beijing", "beijing_open_20251201")]:
                count = db.execute(
                    "SELECT COUNT(*) FROM jobs j JOIN data_sources d ON d.name=j.source "
                    "WHERE j.source=? AND j.detail_status='full_jd' AND d.display_allowed=1", (source,)
                ).fetchone()[0]
                page = self.client.get("/api/jobs", params={"origin": origin, "full_only": 1, "sort": "recent"}).json()
                self.assertEqual(page["total"], count)
                self.assertEqual(len(page["items"]), min(count, 50))
                for row in page["items"]:
                    self.assertEqual((row["source"], row["detail_status"]), (source, "full_jd"))
        self.assertEqual(self.client.get("/api/jobs?origin=unknown").status_code, 422)

    def test_job_pagination_filter_and_full_vs_list_only_detail(self) -> None:
        first = self.client.get("/api/jobs", params={"limit": 10, "offset": 0}).json()
        second = self.client.get("/api/jobs", params={"limit": 10, "offset": 10}).json()
        self.assertGreaterEqual(self.totals[0], 238)
        self.assertEqual(first["total"], self.totals[0])
        self.assertEqual(len(first["items"]), 10)
        self.assertTrue({item["job_id"] for item in first["items"]}.isdisjoint(
            {item["job_id"] for item in second["items"]}
        ))
        occupation = self.client.get("/api/analytics/occupations").json()["data"][0]["label"]
        filtered = self.client.get("/api/jobs", params={"occupation": occupation}).json()
        self.assertTrue(filtered["items"])
        self.assertTrue(all(item["occupation_category"] == occupation for item in filtered["items"]))
        with closing(sqlite3.connect(REAL_DB)) as connection:
            full_id = connection.execute(
                "SELECT j.job_id FROM jobs j JOIN normalized_skills n ON n.job_db_id=j.id "
                "WHERE j.source='boss_zhipin' AND j.detail_status='full_jd' "
                "AND n.normalization_version='stage_f3_rules_v1' ORDER BY j.job_id LIMIT 1"
            ).fetchone()[0]
            list_id = connection.execute(
                "SELECT job_id FROM jobs WHERE source='boss_zhipin' AND detail_status='list_only' ORDER BY job_id LIMIT 1"
            ).fetchone()[0]
        full = self.client.get(f"/api/jobs/{full_id}").json()
        self.assertEqual(full["description_source"], "f1_cleaned")
        self.assertTrue(full["job_description"])
        self.assertEqual(full["normalization_version"], "stage_f3_rules_v1")
        self.assertTrue({"security_id", "lid", "raw_payload", "recruiter_name"}.isdisjoint(full))
        listed = self.client.get(f"/api/jobs/{list_id}").json()
        self.assertIsNone(listed["job_description"])
        self.assertEqual(listed["professional_skills"], [])
        self.assertEqual(listed["soft_skills"], [])


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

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

from jobinsight.api.app import create_app  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.education import EDUCATION_CATEGORIES, normalize_education  # noqa: E402
from jobinsight.services.career_advice_service import (  # noqa: E402
    CareerAdviceService,
    classify_career_skill,
)
from jobinsight.services.education_normalization_service import (  # noqa: E402
    run_education_normalization,
)


REAL_DB = ROOT / "data" / "stage_e2_import_test.db"


class EducationNormalizerTests(unittest.TestCase):
    def test_bachelor_variants_and_english(self) -> None:
        for value in (
            "本科", "统招本科", "统招公办本科", "本科及以上学历",
            "Bachelor's degree or above", "Bachelor’s degree or above",
        ):
            with self.subTest(value=value):
                self.assertEqual(normalize_education(value).education_normalized, "本科")

    def test_college_variants(self) -> None:
        for value in ("大专", "专科", "大专及以上", "全日制大专及以上学历"):
            with self.subTest(value=value):
                self.assertEqual(normalize_education(value).education_normalized, "大专")

    def test_master_and_doctor_variants(self) -> None:
        for value in ("硕士", "硕士研究生", "Master's degree"):
            self.assertEqual(normalize_education(value).education_normalized, "硕士")
        for value in ("博士", "博士研究生", "PhD", "doctoral degree"):
            self.assertEqual(normalize_education(value).education_normalized, "博士")

    def test_unrestricted_empty_and_null(self) -> None:
        self.assertEqual(normalize_education("学历不限").education_normalized, "学历不限")
        self.assertEqual(normalize_education("No degree requirement").education_normalized, "学历不限")
        self.assertEqual(normalize_education("").education_normalized, "未标注")
        self.assertEqual(normalize_education(None).education_normalized, "未标注")

    def test_school_tier_and_uncertain_descriptions_are_not_guessed(self) -> None:
        for value in ("985、211院校", "双一流及以上院校", "学历视岗位情况而定", "研究生"):
            with self.subTest(value=value):
                self.assertEqual(normalize_education(value).education_normalized, "其他")

    def test_explicit_compound_uses_lowest_stated_threshold(self) -> None:
        self.assertEqual(normalize_education("本科、硕士学历").education_normalized, "本科")
        self.assertEqual(normalize_education("硕士或博士").education_normalized, "硕士")


@unittest.skipUnless(REAL_DB.is_file(), "需要本地真实岗位库 data/stage_e2_import_test.db")
class EducationPersistenceAndAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "education.db"
        shutil.copy2(REAL_DB, self.database_path)
        with closing(sqlite3.connect(self.database_path)) as db:
            self.boss_count = db.execute("SELECT COUNT(*) FROM jobs WHERE source='boss_zhipin'").fetchone()[0]
            self.job_count = db.execute(
                "SELECT COUNT(*) FROM jobs j JOIN data_sources ds ON ds.name=j.source WHERE ds.display_allowed=1"
            ).fetchone()[0]
        self.assertGreaterEqual(self.boss_count, 238)
        self.assertGreaterEqual(self.job_count, 238)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_persistence_is_idempotent_and_preserves_raw_fields(self) -> None:
        with closing(sqlite3.connect(self.database_path)) as connection:
            before = connection.execute(
                "SELECT job_id,education FROM jobs ORDER BY id"
            ).fetchall()
            extraction_before = connection.execute(
                "SELECT id,education FROM job_extractions ORDER BY id"
            ).fetchall()
        first = run_education_normalization(self.database_path)
        second = run_education_normalization(self.database_path)
        self.assertEqual(first["normalized_distribution"], second["normalized_distribution"])
        self.assertEqual(sum(second["normalized_distribution"].values()), self.boss_count)
        self.assertTrue(all(second["data_protection"].values()))
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM normalized_education WHERE source='boss_zhipin'"
            ).fetchone()[0], self.boss_count)
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM normalized_education n JOIN data_sources ds ON ds.name=n.source "
                "WHERE ds.display_allowed=1"
            ).fetchone()[0], self.job_count)
            self.assertEqual(before, connection.execute("SELECT job_id,education FROM jobs ORDER BY id").fetchall())
            self.assertEqual(extraction_before, connection.execute("SELECT id,education FROM job_extractions ORDER BY id").fetchall())

    def test_api_uses_exactly_seven_categories_and_preserves_detail_raw_value(self) -> None:
        run_education_normalization(self.database_path)
        with TestClient(create_app(self.database_path)) as client:
            payload = client.get("/api/analytics/education").json()
            self.assertEqual([item["label"] for item in payload["data"]], list(EDUCATION_CATEGORIES))
            self.assertEqual(sum(item["count"] for item in payload["data"]), self.job_count)
            self.assertEqual(payload["sample_size"], self.job_count)
            with Database(self.database_path).connect() as connection:
                row = connection.execute(
                    "SELECT job_id FROM normalized_education "
                    "WHERE education_raw IS NOT NULL ORDER BY job_id LIMIT 1"
                ).fetchone()
            detail = client.get(f"/api/jobs/{row['job_id']}").json()
            self.assertIn(detail["education_normalized"], EDUCATION_CATEGORIES)
            self.assertTrue(detail["extracted_education"] or detail["education"])


@unittest.skipUnless(REAL_DB.is_file(), "需要本地真实岗位库 data/stage_e2_import_test.db")
class SkillDemandOptimizationTests(unittest.TestCase):
    def test_f3_taxonomy_maps_to_three_display_groups(self) -> None:
        self.assertEqual(classify_career_skill("professional", "编程语言"), "professional")
        self.assertEqual(classify_career_skill("soft", "软技能"), "soft")
        self.assertEqual(classify_career_skill("professional", "其他待分类"), "other")

    def test_real_statistics_are_distinct_job_counts_stably_sorted_and_matchable(self) -> None:
        analysis = CareerAdviceService(Database(REAL_DB)).analyze(
            "软件开发", ["java", "PYTHON"]
        )
        pairs = [(item.job_count, item.skill.casefold()) for item in analysis.skill_statistics]
        self.assertEqual(pairs, sorted(pairs, key=lambda item: (-item[0], item[1])))
        statistics = {item.skill: item for item in analysis.skill_statistics}
        with Database(REAL_DB).connect() as connection:
            for skill, original_minimum in (("Java", 9), ("MySQL", 8)):
                count = connection.execute(
                    """SELECT COUNT(DISTINCT j.id)
                    FROM jobs j JOIN normalized_skills n ON j.id=n.job_db_id
                    JOIN job_extractions e ON e.id=n.extraction_id AND e.job_db_id=j.id
                    WHERE j.occupation_category='软件开发' AND n.normalized_skill=? COLLATE NOCASE
                      AND e.status='success' AND n.quality_status='accepted'
                      AND n.normalization_version='stage_f3_rules_v1'
                      AND n.prompt_version='stage_f2_real_v2'""",
                    (skill,),
                ).fetchone()[0]
                self.assertGreaterEqual(count, original_minimum)
                self.assertEqual(statistics[skill].job_count, count)
        self.assertTrue(statistics["Java"].matched)
        self.assertTrue(statistics["Python"].matched)
        self.assertNotIn("Java", analysis.unmatched_required_skills)
        other_skills = {
            item.skill for item in analysis.skill_statistics if item.category == "other"
        }
        self.assertTrue(other_skills)
        self.assertTrue(other_skills.isdisjoint(analysis.unmatched_required_skills))

    def test_duplicate_normalized_skill_in_one_job_does_not_increase_frequency(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database_path = Path(directory) / "skills.db"
            shutil.copy2(REAL_DB, database_path)
            database = Database(database_path)
            service = CareerAdviceService(database)
            before = {
                item.skill: item.job_count
                for item in service.analyze("软件开发", ["Git"]).skill_statistics
            }
            with database.connect() as connection:
                row = connection.execute(
                    """
                    SELECT ns.job_db_id,ns.extraction_id,ns.source,ns.job_id,
                           ns.model_requested,ns.prompt_version,ns.normalization_version
                    FROM normalized_skills ns JOIN jobs j ON j.source=ns.source AND j.job_id=ns.job_id
                    WHERE j.occupation_category='软件开发' AND ns.normalized_skill='Java'
                    LIMIT 1
                    """
                ).fetchone()
                connection.execute(
                    """
                    INSERT INTO normalized_skills (
                        job_db_id,extraction_id,source,job_id,model_requested,prompt_version,
                        normalization_version,original_skill,normalized_skill,
                        original_skill_type,skill_type,skill_category,quality_status,
                        normalization_reason,created_at,updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (*tuple(row), "JAVA duplicate fixture", "Java", "professional",
                     "professional", "编程语言", "accepted", "test_duplicate",
                     "2026-11-13T00:00:00Z", "2026-11-13T00:00:00Z"),
                )
            after = {
                item.skill: item.job_count
                for item in service.analyze("软件开发", ["Git"]).skill_statistics
            }
            self.assertEqual(before["Java"], after["Java"])


if __name__ == "__main__":
    unittest.main()

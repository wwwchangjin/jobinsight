from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.db import Database  # noqa: E402
from jobinsight.llm.career_advisor import (  # noqa: E402
    CareerAdviceValidationError,
    CareerAdvisor,
)
from jobinsight.llm.deepseek_client import DeepSeekResponse, TokenUsage  # noqa: E402
from jobinsight.services.career_advice_service import (  # noqa: E402
    CareerAdviceService,
    NoValidExtractionError,
    OccupationNotFoundError,
    SMALL_SAMPLE_WARNING,
)
from scripts.build_stage_c_demo import build_demo  # noqa: E402


class FixtureCareerClient:
    def __init__(self, payload: dict | None = None) -> None:
        self.calls = 0
        self.messages = None
        self.payload = payload or {
            "summary": "你已声明掌握 Python、MySQL 和 Git；当前样本仅用于功能演示。",
            "learning_priorities": [
                {"skill": "Django", "reason": "当前样本岗位明确提及该技能。"}
            ],
            "learning_steps": [
                {"step": 1, "action": "完成 Django 路由与数据模型练习。"}
            ],
            "practice_project": "实现一个使用 Django 和 MySQL 的任务管理 API。",
        }

    def chat_json(self, messages, *, max_tokens=1600):
        self.calls += 1
        self.messages = messages
        return DeepSeekResponse(
            content=json.dumps(self.payload, ensure_ascii=False),
            model="mock-deepseek",
            usage=TokenUsage(20, 10, 30),
        )


class StageDCareerAdviceServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "career.db"
        build_demo(self.database_path)
        self.database = Database(self.database_path)
        self.service = CareerAdviceService(self.database)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_target_occupation_uses_its_extracted_job(self) -> None:
        analysis = self.service.analyze("软件开发", ["Python"])
        self.assertEqual(analysis.occupation, "软件开发")
        self.assertEqual(analysis.sample_size, 1)
        self.assertEqual(analysis.dataset_type, "synthetic_demo")
        self.assertEqual(
            {item.skill for item in analysis.skill_statistics},
            {"Python", "Django", "MySQL", "Git", "团队协作能力"},
        )

    def test_matched_and_unmatched_required_skills(self) -> None:
        analysis = self.service.analyze("软件开发", ["Python", "MySQL", "Git"])
        self.assertEqual(set(analysis.matched_skills), {"Python", "MySQL", "Git"})
        self.assertEqual(
            set(analysis.unmatched_required_skills), {"Django", "团队协作能力"}
        )

    def test_user_skill_case_alias_and_deduplication(self) -> None:
        analysis = self.service.analyze(
            "软件开发", [" python ", "PYTHON", "MySQL", "mysql", "Git"]
        )
        self.assertEqual(analysis.user_skills, ["python", "MySQL", "Git"])
        self.assertEqual(set(analysis.matched_skills), {"Python", "MySQL", "Git"})

    def test_javascript_alias_is_explicit_and_safe(self) -> None:
        with self.database.connect() as connection:
            connection.execute(
                """
                UPDATE job_extractions
                SET professional_skills_json='["JavaScript"]', updated_at='9999-01-01T00:00:00Z'
                WHERE source='boss_zhipin_synthetic' AND job_id='synthetic-b-software-001'
                """
            )
        analysis = self.service.analyze("软件开发", ["js"])
        self.assertEqual(analysis.matched_skills, ["JavaScript"])

    def test_latest_successful_version_is_selected_once_per_job(self) -> None:
        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO job_extractions (
                    job_db_id, source, job_id, model_requested, model_response,
                    prompt_version, status, input_quality, education,
                    experience_years_min, professional_skills_json,
                    soft_skills_json, certificates_json, prompt_tokens,
                    completion_tokens, total_tokens, started_at, finished_at,
                    created_at, updated_at
                )
                SELECT job_db_id, source, job_id, 'newer-model', 'newer-model',
                       'stage_d_test', 'success', input_quality, education,
                       experience_years_min, '["Python", "Redis"]', '[]', '[]',
                       0, 0, 0, '9999-01-01T00:00:00Z', '9999-01-01T00:00:00Z',
                       '9999-01-01T00:00:00Z', '9999-01-01T00:00:00Z'
                FROM job_extractions
                WHERE source='boss_zhipin_synthetic'
                  AND job_id='synthetic-b-software-001'
                ORDER BY id DESC LIMIT 1
                """
            )
        analysis = self.service.analyze("软件开发", ["Python"])
        statistics = {item.skill: item.job_count for item in analysis.skill_statistics}
        self.assertEqual(analysis.sample_size, 1)
        self.assertEqual(statistics, {"Python": 1, "Redis": 1})

    def test_unknown_occupation_has_clear_error(self) -> None:
        with self.assertRaises(OccupationNotFoundError):
            self.service.analyze("不存在的职业", ["Excel"])

    def test_occupation_without_valid_extraction_has_clear_error(self) -> None:
        with self.database.connect() as connection:
            connection.execute(
                "DELETE FROM job_extractions WHERE job_id='synthetic-b-software-001'"
            )
        with self.assertRaises(NoValidExtractionError):
            self.service.analyze("软件开发", ["Python"])

    def test_empty_user_skills_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "At least one"):
            self.service.analyze("软件开发", [" "])

    def test_display_authorization_is_applied_before_analysis(self) -> None:
        with self.database.connect() as connection:
            connection.execute(
                "UPDATE data_sources SET display_allowed=0 "
                "WHERE name='boss_zhipin_synthetic'"
            )
        with self.assertRaises(OccupationNotFoundError):
            self.service.analyze("软件开发", ["Python"])

    def test_small_sample_warning_is_explicit(self) -> None:
        analysis = self.service.analyze("软件开发", ["Python"])
        self.assertEqual(analysis.sample_warning, SMALL_SAMPLE_WARNING)

    def test_career_advisor_validates_json_and_uses_only_aggregates(self) -> None:
        analysis = self.service.analyze(
            "软件开发", ["Python", "MySQL", "Git", "团队协作能力"]
        )
        client = FixtureCareerClient()
        advice, model, usage = CareerAdvisor(client).generate(analysis)
        self.assertEqual(model, "mock-deepseek")
        self.assertEqual(usage.total_tokens, 30)
        self.assertEqual(advice.learning_priorities[0].skill, "Django")
        sent = client.messages[-1]["content"]
        self.assertIn('"sample_size": 1', sent)
        self.assertNotIn("job_description", sent)
        self.assertIn("job_count 较高", client.messages[0]["content"])

    def test_career_advisor_does_not_recommend_a_matched_skill(self) -> None:
        analysis = self.service.analyze("软件开发", ["Python"])
        client = FixtureCareerClient(
            {
                "summary": "演示建议。",
                "learning_priorities": [
                    {"skill": "Python", "reason": "用户已经声明掌握。"}
                ],
                "learning_steps": [{"step": 1, "action": "练习。"}],
                "practice_project": "练习项目。",
            }
        )
        with self.assertRaises(CareerAdviceValidationError):
            CareerAdvisor(client).generate(analysis)

    def test_career_advisor_rejects_invented_priority(self) -> None:
        analysis = self.service.analyze("软件开发", ["Python"])
        client = FixtureCareerClient(
            {
                "summary": "演示建议。",
                "learning_priorities": [
                    {"skill": "Kubernetes", "reason": "输入数据未提及。"}
                ],
                "learning_steps": [{"step": 1, "action": "练习。"}],
                "practice_project": "练习项目。",
            }
        )
        with self.assertRaises(CareerAdviceValidationError):
            CareerAdvisor(client).generate(analysis)


if __name__ == "__main__":
    unittest.main()

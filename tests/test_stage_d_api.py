from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.api.app import create_app  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.llm import (  # noqa: E402
    DeepSeekAPIError,
    DeepSeekResponse,
    MissingAPIKeyError,
    TokenUsage,
)
from scripts.build_stage_c_demo import build_demo  # noqa: E402


VALID_ADVICE = {
    "summary": "你已声明掌握三项样本需求技能；当前样本仅用于功能演示。",
    "learning_priorities": [
        {"skill": "Django", "reason": "一个合成样本岗位提及该技能。"}
    ],
    "learning_steps": [{"step": 1, "action": "完成 Django 基础练习。"}],
    "practice_project": "制作一个 Django 任务管理 API。",
}


class FakeClient:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def chat_json(self, messages, *, max_tokens=1600):
        self.calls += 1
        if self.error:
            raise self.error
        return DeepSeekResponse(
            json.dumps(VALID_ADVICE, ensure_ascii=False),
            "mock-deepseek",
            TokenUsage(40, 20, 60),
        )


class StageDCareerAdviceAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary.name) / "career-api.db"
        build_demo(self.database_path)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _post(self, factory, payload=None):
        with TestClient(
            create_app(self.database_path, career_client_factory=factory), client=("127.0.0.1", 50000)
        ) as client:
            return client.post(
                "/api/career/advice",
                json=payload
                or {
                    "occupation": "软件开发",
                    "user_skills": ["Python", "MySQL", "Git", "团队协作能力"],
                    "generate_ai_advice": True,
                },
            )

    def test_occupation_options_distinguish_jobs_from_advice_samples(self) -> None:
        with Database(self.database_path).connect() as db:
            db.execute(
                "UPDATE job_extractions SET status='failed' WHERE job_id IN "
                "(SELECT job_id FROM jobs WHERE occupation_category='软件开发')"
            )
        with TestClient(create_app(self.database_path)) as client:
            groups = client.get("/api/analytics/occupations").json()["data"]
            empty = next(g for g in groups if g["label"] == "软件开发")
            self.assertGreater(empty["count"], 0)
            self.assertEqual(empty["sample_size"], 0)
            for group in groups:
                response = client.post("/api/career/advice", json={
                    "occupation": group["label"], "user_skills": ["Python"], "generate_ai_advice": False
                })
                if group["sample_size"] == 0:
                    self.assertEqual(response.status_code, 409)
                    self.assertIn("暂无有效", response.json()["detail"])
                else:
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["data"]["sample_size"], group["sample_size"])

    def test_normal_deepseek_response_is_returned_with_gap(self) -> None:
        fake = FakeClient()
        response = self._post(lambda: fake)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertTrue(response.json()["success"])
        self.assertEqual(data["ai_advice_status"], "success")
        self.assertEqual(data["ai_model"], "mock-deepseek")
        self.assertEqual(data["ai_usage"]["total_tokens"], 60)
        self.assertEqual(data["unmatched_required_skills"], ["Django"])
        self.assertEqual(fake.calls, 1)

    def test_generate_false_returns_rule_analysis_without_model_call(self) -> None:
        def should_not_run():
            raise AssertionError("client factory must not be called")

        response = self._post(
            should_not_run,
            {
                "occupation": "软件开发",
                "user_skills": ["Python"],
                "generate_ai_advice": False,
            },
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["ai_advice_status"], "not_requested")
        self.assertIsNone(data["ai_advice"])
        self.assertIn("Django", data["unmatched_required_skills"])

    def test_deepseek_failure_keeps_rule_analysis(self) -> None:
        response = self._post(
            lambda: FakeClient(error=DeepSeekAPIError("synthetic API failure"))
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["ai_advice_status"], "failed")
        self.assertIn("synthetic API failure", data["ai_error"])
        self.assertGreater(len(data["skill_statistics"]), 0)

    def test_missing_api_key_is_friendly_and_keeps_rule_analysis(self) -> None:
        def missing_key():
            raise MissingAPIKeyError("not configured")

        response = self._post(missing_key)
        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["ai_advice_status"], "unavailable")
        self.assertIn("DEEPSEEK_API_KEY", data["ai_error"])
        self.assertGreater(len(data["matched_skills"]), 0)

    def test_empty_skills_and_abnormal_types_are_validation_errors(self) -> None:
        for skills in ([], ["  "], "Python", [123]):
            with self.subTest(skills=skills):
                response = self._post(
                    lambda: FakeClient(),
                    {
                        "occupation": "软件开发",
                        "user_skills": skills,
                        "generate_ai_advice": False,
                    },
                )
                self.assertEqual(response.status_code, 422)

    def test_unknown_occupation_is_404(self) -> None:
        response = self._post(
            lambda: FakeClient(),
            {
                "occupation": "不存在的职业",
                "user_skills": ["Python"],
                "generate_ai_advice": False,
            },
        )
        self.assertEqual(response.status_code, 404)

    def test_source_without_llm_permission_does_not_call_model(self) -> None:
        with Database(self.database_path).connect() as connection:
            connection.execute(
                "UPDATE data_sources SET llm_processing_allowed=0 "
                "WHERE name='boss_zhipin_synthetic'"
            )
        fake = FakeClient()
        response = self._post(lambda: fake)
        data = response.json()["data"]
        self.assertEqual(data["ai_advice_status"], "unavailable")
        self.assertEqual(fake.calls, 0)

    def test_request_limits_are_enforced(self) -> None:
        response = self._post(
            lambda: FakeClient(),
            {
                "occupation": "软件开发",
                "user_skills": [f"skill-{index}" for index in range(21)],
                "generate_ai_advice": False,
            },
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.llm import (  # noqa: E402
    DeepSeekResponse,
    ExtractionValidationError,
    JobExtractor,
    SYSTEM_PROMPT_V2,
    TokenUsage,
)


class V2PayloadClient:
    def __init__(self, payload: dict[str, object] | str) -> None:
        self.payload = payload
        self.messages = None

    def chat_json(self, messages, *, max_tokens=1200):
        self.messages = messages
        content = self.payload if isinstance(self.payload, str) else json.dumps(
            self.payload, ensure_ascii=False
        )
        return DeepSeekResponse(
            content=content,
            model="deepseek-flash",
            usage=TokenUsage(20, 10, 30),
            request_id="v2-test",
        )


def v2_payload(*, professional=None, soft=None, education=None, years=None, certificates=None):
    return {
        "education": education,
        "experience_years_min": years,
        "professional_skills": professional or [],
        "soft_skills": soft or [],
        "certificates": certificates or [],
    }


class F2PromptV2Tests(unittest.TestCase):
    def _extract(self, payload, jd, *, title="LOCAL_ONLY_TITLE"):
        client = V2PayloadClient(payload)
        result = JobExtractor(
            client,
            system_prompt=SYSTEM_PROMPT_V2,
            include_job_title=False,
            skill_policy="v2",
        ).extract(
            job_id="v2-test-job",
            job_title=title,
            job_description=jd,
            input_quality="clean:f1-test",
        )
        return result, client

    def test_specific_technologies_are_preserved_independently(self) -> None:
        skills = [
            "Python", "asyncio", "FastAPI", "Django", "PostgreSQL", "MySQL",
            "Redis", "Java", "Spring Boot", "Vue", "React",
        ]
        result, _client = self._extract(
            v2_payload(professional=skills),
            "明确要求掌握" + "、".join(skills) + "。",
        )
        self.assertEqual(result.professional_skills, skills)

    def test_professional_skills_have_no_quantity_limit(self) -> None:
        skills = [f"Tool{i:02d}" for i in range(30)]
        result, _client = self._extract(
            v2_payload(professional=skills),
            "需要使用" + "、".join(skills) + "。",
        )
        self.assertEqual(len(result.professional_skills), 30)

    def test_whole_work_duty_is_rejected_as_professional_skill(self) -> None:
        duty = "负责公司日常业务运营"
        with self.assertRaisesRegex(ExtractionValidationError, "work-duty"):
            self._extract(v2_payload(professional=[duty]), duty + "。")

    def test_explicit_capabilities_inside_duty_can_be_extracted_separately(self) -> None:
        skills = ["供应商开发", "成本谈判", "交付周期管理"]
        result, _client = self._extract(
            v2_payload(professional=skills),
            "负责供应商开发、成本谈判和交付周期管理。",
        )
        self.assertEqual(result.professional_skills, skills)

    def test_overlong_unsplit_capability_list_is_rejected(self) -> None:
        value = "电机零部件供应商开发、评估、比价、定点、成本谈判、交期管控、异常跟进"
        with self.assertRaisesRegex(ExtractionValidationError, "overlong"):
            self._extract(v2_payload(professional=[value]), value + "。")

    def test_personality_only_description_is_not_a_soft_skill(self) -> None:
        with self.assertRaisesRegex(ExtractionValidationError, "personality-only"):
            self._extract(v2_payload(soft=["性格开朗"]), "要求性格开朗。")

    def test_explicit_communication_and_coordination_are_allowed(self) -> None:
        result, _client = self._extract(
            v2_payload(soft=["沟通能力", "组织协调"]),
            "要求具备沟通能力和组织协调能力。",
        )
        self.assertEqual(result.soft_skills, ["沟通能力", "组织协调"])

    def test_different_technologies_are_not_merged_or_normalized(self) -> None:
        skills = ["FastAPI", "Django", "PostgreSQL", "SQL"]
        result, _client = self._extract(
            v2_payload(professional=skills),
            "熟悉FastAPI、Django、PostgreSQL和SQL。",
        )
        self.assertEqual(result.professional_skills, skills)

    def test_v2_response_keeps_existing_business_fields_without_job_title(self) -> None:
        result, _client = self._extract(v2_payload(), "负责资料整理。")
        self.assertEqual(result.job_title, "LOCAL_ONLY_TITLE")
        self.assertEqual(result.professional_skills, [])
        self.assertEqual(result.soft_skills, [])
        self.assertIsNone(result.education)
        self.assertIsNone(result.experience_years_min)
        self.assertEqual(result.certificates, [])

    def test_job_title_is_neither_sent_nor_accepted_in_v2_response(self) -> None:
        title = "SECRET_DATABASE_TITLE"
        _result, client = self._extract(v2_payload(), "只包含清洗后的JD。", title=title)
        sent = json.dumps(client.messages, ensure_ascii=False)
        self.assertNotIn(title, sent)
        self.assertNotIn("job_title", sent)
        incoming = v2_payload()
        incoming["job_title"] = title
        with self.assertRaisesRegex(ExtractionValidationError, "extra"):
            self._extract(incoming, "只包含清洗后的JD。", title=title)

    def test_ungrounded_v2_skill_is_discarded_not_persisted(self) -> None:
        result, _client = self._extract(
            v2_payload(professional=["Python", "原文不存在的改写技能"]),
            "明确要求Python。",
        )
        self.assertEqual(result.professional_skills, ["Python"])


if __name__ == "__main__":
    unittest.main()

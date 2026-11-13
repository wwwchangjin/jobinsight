from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from jobinsight.llm.deepseek_client import (  # noqa: E402
    DeepSeekAPIError,
    DeepSeekResponse,
    TokenUsage,
)
from jobinsight.llm.job_extractor import (  # noqa: E402
    EmptyJobDescriptionError,
    ExtractionValidationError,
    JobExtractor,
)


class FakeClient:
    def __init__(self, payload=None, *, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.messages = None

    def chat_json(self, messages, *, max_tokens=1200):
        self.messages = messages
        if self.error:
            raise self.error
        content = self.payload if isinstance(self.payload, str) else json.dumps(
            self.payload, ensure_ascii=False
        )
        return DeepSeekResponse(
            content=content,
            model="deepseek-chat",
            usage=TokenUsage(100, 30, 130),
            request_id="synthetic-request",
        )


def payload(
    title: str,
    *,
    education=None,
    years=None,
    professional=None,
    soft=None,
    certificates=None,
):
    return {
        "job_title": title,
        "education": education,
        "experience_years_min": years,
        "professional_skills": professional or [],
        "soft_skills": soft or [],
        "certificates": certificates or [],
    }


class JobExtractorTests(unittest.TestCase):
    def _extract(self, response_payload, title, jd, job_id="synthetic-1"):
        client = FakeClient(response_payload)
        result = JobExtractor(client).extract(
            job_id=job_id,
            job_title=title,
            job_description=jd,
            input_quality="synthetic_full_jd",
        )
        return result, client

    def test_normal_accounting_json_is_validated_and_associated(self) -> None:
        title = "财务会计"
        jd = "本科及以上学历，2年以上经验，熟练使用Excel和金蝶财务软件，持有初级会计职称，具备沟通能力。"
        result, client = self._extract(
            payload(
                title,
                education="本科及以上",
                years=2,
                professional=["Excel", "金蝶财务软件"],
                soft=["沟通能力"],
                certificates=["初级会计职称"],
            ),
            title,
            jd,
            job_id="synthetic-accounting",
        )
        self.assertEqual(result.job_id, "synthetic-accounting")
        self.assertEqual(result.experience_years_min, 2)
        self.assertEqual(result.usage.total_tokens, 130)
        self.assertIn("软件", client.messages[0]["content"])
        self.assertIn("财会", client.messages[0]["content"])

    def test_different_occupations_keep_explicit_domain_skills(self) -> None:
        cases = [
            ("机械设计工程师", "5年以上经验，熟练使用SolidWorks，具备团队协作能力。", 5, "SolidWorks", "团队协作能力"),
            ("中学数学教师", "2年以上教学经验，能够进行课程设计，具备沟通能力。", 2, "课程设计", "沟通能力"),
            ("仓储物流主管", "2年以上仓储经验，熟悉WMS，具备协调能力。", 2, "WMS", "协调能力"),
            ("平面设计师", "1年以上设计经验，熟练使用Photoshop，具备审美能力。", 1, "Photoshop", "审美能力"),
        ]
        for title, jd, years, skill, soft in cases:
            with self.subTest(title=title):
                result, _ = self._extract(
                    payload(title, years=years, professional=[skill], soft=[soft]),
                    title,
                    jd,
                )
                self.assertEqual(result.professional_skills, [skill])
                self.assertEqual(result.soft_skills, [soft])

    def test_missing_education_and_experience_use_null(self) -> None:
        title = "行政助理"
        result, _ = self._extract(
            payload(title, professional=["Excel"]),
            title,
            "熟练使用Excel，负责文件归档。",
        )
        self.assertIsNone(result.education)
        self.assertIsNone(result.experience_years_min)

    def test_empty_skill_lists_are_allowed(self) -> None:
        title = "销售助理"
        result, _ = self._extract(payload(title), title, "负责整理合成订单。")
        self.assertEqual(result.professional_skills, [])
        self.assertEqual(result.soft_skills, [])
        self.assertEqual(result.certificates, [])

    def test_empty_jd_is_rejected_before_api_call(self) -> None:
        client = FakeClient(payload("职位"))
        with self.assertRaises(EmptyJobDescriptionError):
            JobExtractor(client).extract(
                job_id="synthetic-empty",
                job_title="职位",
                job_description="  ",
                input_quality="synthetic_partial_jd",
            )
        self.assertIsNone(client.messages)

    def test_invalid_json_is_rejected(self) -> None:
        client = FakeClient("not-json")
        with self.assertRaisesRegex(ExtractionValidationError, "invalid JSON"):
            JobExtractor(client).extract(
                job_id="synthetic-invalid",
                job_title="职位",
                job_description="明确的合成岗位说明。",
                input_quality="synthetic_full_jd",
            )

    def test_api_error_is_propagated(self) -> None:
        client = FakeClient(error=DeepSeekAPIError("service unavailable"))
        with self.assertRaisesRegex(DeepSeekAPIError, "service unavailable"):
            JobExtractor(client).extract(
                job_id="synthetic-error",
                job_title="职位",
                job_description="明确的合成岗位说明。",
                input_quality="synthetic_full_jd",
            )

    def test_hallucinated_skill_is_rejected_by_grounding_check(self) -> None:
        title = "市场专员"
        with self.assertRaisesRegex(ExtractionValidationError, "not explicitly present"):
            self._extract(
                payload(title, professional=["Python"]),
                title,
                "负责市场调研和活动策划。",
            )

    def test_unknown_fields_are_rejected(self) -> None:
        title = "市场专员"
        response = payload(title)
        response["invented"] = "value"
        with self.assertRaisesRegex(ExtractionValidationError, "extra"):
            self._extract(response, title, "负责市场调研。")


if __name__ == "__main__":
    unittest.main()

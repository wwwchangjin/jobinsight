from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import run_llm_extraction as runner


class FakeExtracted:
    def __init__(self, job_id: str) -> None:
        self.job_id = job_id

    def as_dict(self):
        return {
            "job_id": self.job_id,
            "job_title": "合成岗位",
            "education": None,
            "experience_years_min": None,
            "professional_skills": [],
            "soft_skills": [],
            "certificates": [],
            "input_quality": "synthetic_full_jd",
            "model": "mock-model",
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
        }


class FakeExtractor:
    calls = 0

    def __init__(self, client, *, max_tokens=1200) -> None:
        pass

    def extract(self, **kwargs):
        type(self).calls += 1
        if type(self).calls == 1:
            raise RuntimeError("synthetic per-item failure")
        return FakeExtracted(kwargs["job_id"])


class LLMBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        FakeExtractor.calls = 0
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_non_synthetic_input_is_rejected(self) -> None:
        path = self.root / "real.json"
        path.write_text(json.dumps({"jobs": []}), encoding="utf-8")
        with self.assertRaisesRegex(runner.BatchInputError, "fixture_kind=synthetic"):
            runner._load_synthetic_jobs(path)

    def test_one_item_failure_does_not_abort_batch(self) -> None:
        input_path = self.root / "synthetic.json"
        output_path = self.root / "result.json"
        input_path.write_text(
            json.dumps(
                {
                    "fixture_kind": "synthetic",
                    "dataset_name": "batch-test",
                    "jobs": [
                        {
                            "job_id": "synthetic-fail",
                            "job_title": "合成岗位",
                            "job_description": "合成说明一",
                            "input_quality": "synthetic_full_jd",
                        },
                        {
                            "job_id": "synthetic-success",
                            "job_title": "合成岗位",
                            "job_description": "合成说明二",
                            "input_quality": "synthetic_full_jd",
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with (
            mock.patch.object(runner, "DeepSeekClient", return_value=object()),
            mock.patch.object(runner, "JobExtractor", FakeExtractor),
        ):
            exit_code = runner.main(
                ["--input", str(input_path), "--output", str(output_path)]
            )
        result = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(exit_code, 1)
        self.assertEqual(result["summary"]["attempted"], 2)
        self.assertEqual(result["summary"]["failed"], 1)
        self.assertEqual(result["summary"]["succeeded"], 1)
        self.assertEqual(result["results"][1]["job_id"], "synthetic-success")


if __name__ == "__main__":
    unittest.main()

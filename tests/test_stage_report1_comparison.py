from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from experiments.stage_report1_comparison.experiment import (  # noqa: E402
    EXPERIMENT_OCCUPATIONS,
    ExperimentInputError,
    ExperimentSample,
    TraditionalExtractor,
    _experience_bucket,
    prepare_phase_one,
)


REAL_DB = ROOT / "data" / "stage_e2_import_test.db"
CLEANED = ROOT / "data" / "processed" / "boss" / "202611" / "cleaned_jds.jsonl"
SKILLS = ROOT / "config" / "skill_normalization.json"


def _sample(jd: str) -> ExperimentSample:
    return ExperimentSample(
        sample_order=1,
        source="boss_zhipin",
        job_id="test-job",
        occupation_category="软件开发",
        cleaned_jd=jd,
        jd_length=len(jd),
        original_length=len(jd),
        cleaning_version="test",
        database_original_jd_length=len(jd),
        extraction_id=1,
    )


class TraditionalExtractorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.extractor = TraditionalExtractor(SKILLS)

    def test_education_and_experience_are_extracted_from_jd(self) -> None:
        result = self.extractor.extract(
            _sample("任职要求：统招本科及以上学历，具有3-5年相关工作经验。")
        )
        self.assertEqual(result["education"], "本科")
        self.assertEqual(result["experience"], "3-5年")

    def test_experience_special_categories(self) -> None:
        self.assertEqual(self.extractor.extract_experience("经验不限"), "经验不限")
        self.assertEqual(self.extractor.extract_experience("接受应届毕业生"), "应届生")
        self.assertEqual(self.extractor.extract_experience("在校生实习岗位"), "在校/实习")

    def test_f3_aliases_are_normalized_and_deduplicated(self) -> None:
        professional, soft = self.extractor.extract_skills(
            "熟悉 JS、JavaScript、MySQL、mysql、Git，具备沟通能力和团队协作。"
        )
        self.assertEqual(professional.count("JavaScript"), 1)
        self.assertEqual(professional.count("MySQL"), 1)
        self.assertIn("Git", professional)
        self.assertEqual(soft, ["团队协作", "沟通能力"])

    def test_ascii_boundaries_do_not_match_java_inside_javascript(self) -> None:
        professional, _soft = self.extractor.extract_skills("熟悉 JavaScript 开发。")
        self.assertIn("JavaScript", professional)
        self.assertNotIn("Java", professional)

    def test_ai_year_adapter_categories_are_deterministic(self) -> None:
        self.assertEqual(_experience_bucket(None), "未标注")
        self.assertEqual(_experience_bucket(2), "1-3年")
        self.assertEqual(_experience_bucket(5), "5-10年")
        self.assertEqual(_experience_bucket(10), "10年以上")


@unittest.skipUnless(
    REAL_DB.is_file() and CLEANED.is_file(),
    "需要本地真实岗位库与清洗结果",
)
class PhaseOneIntegrationTests(unittest.TestCase):
    def test_real_scope_preparation_is_read_only_reproducible_and_complete(self) -> None:
        before_stat = REAL_DB.stat()
        with tempfile.TemporaryDirectory() as directory:
            first_dir = Path(directory) / "first"
            second_dir = Path(directory) / "second"
            first = prepare_phase_one(
                database_path=REAL_DB,
                cleaned_jds_path=CLEANED,
                skill_config_path=SKILLS,
                output_directory=first_dir,
                seed=20261113,
            )
            second = prepare_phase_one(
                database_path=REAL_DB,
                cleaned_jds_path=CLEANED,
                skill_config_path=SKILLS,
                output_directory=second_dir,
                seed=20261113,
            )
            self.assertEqual(first["sample_count"], 24)
            self.assertEqual(first["traditional_success"], 24)
            self.assertEqual(first["ai_results_reused"], 24)
            self.assertEqual(first["deepseek_calls"], 0)
            manifest1 = json.loads((first_dir / "sample_manifest.json").read_text(encoding="utf-8"))
            manifest2 = json.loads((second_dir / "sample_manifest.json").read_text(encoding="utf-8"))
            ids1 = [row["job_id"] for row in manifest1["samples"]]
            ids2 = [row["job_id"] for row in manifest2["samples"]]
            self.assertEqual(ids1, ids2)
            self.assertEqual(len(ids1), len(set(ids1)))
            self.assertEqual(
                manifest1["occupation_counts"],
                {category: 3 for category in EXPERIMENT_OCCUPATIONS},
            )
            traditional_ids = [
                json.loads(line)["job_id"]
                for line in (first_dir / "traditional_results.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            ai_rows = [
                json.loads(line)
                for line in (first_dir / "ai_results.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(traditional_ids, ids1)
            self.assertEqual([row["job_id"] for row in ai_rows], ids1)
            self.assertTrue(all(row["reused_existing_result"] for row in ai_rows))
            self.assertTrue(all(not row["supplemented_with_api"] for row in ai_rows))
        after_stat = REAL_DB.stat()
        self.assertEqual(before_stat.st_size, after_stat.st_size)
        self.assertEqual(before_stat.st_mtime_ns, after_stat.st_mtime_ns)

    def test_insufficient_occupation_stops_instead_of_reusing_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            shortened = Path(directory) / "short.jsonl"
            rows = [
                json.loads(line)
                for line in CLEANED.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            removed_category = "金融财会"
            kept = []
            remaining = 2
            for row in rows:
                if row["occupation_category"] == removed_category:
                    if remaining <= 0:
                        continue
                    remaining -= 1
                kept.append(row)
            shortened.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in kept),
                encoding="utf-8",
            )
            with self.assertRaises(ExperimentInputError):
                prepare_phase_one(
                    database_path=REAL_DB,
                    cleaned_jds_path=shortened,
                    skill_config_path=SKILLS,
                    output_directory=Path(directory) / "output",
                )


if __name__ == "__main__":
    unittest.main()

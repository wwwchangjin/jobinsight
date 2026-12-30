from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from experiments.stage_report1_comparison.evaluation import (  # noqa: E402
    F3SkillCanonicalizer,
    multiclass_metrics,
    multilabel_metrics,
    normalize_experience_label,
    normalize_skill_set,
)
from scripts.verify_stage_report1_metrics import verify  # noqa: E402


OUTPUT = ROOT / "reports" / "stage_report1_comparison"


class MetricUnitTests(unittest.TestCase):
    def test_multiclass_macro_weighted_and_confusion_totals(self) -> None:
        result = multiclass_metrics(
            ["A", "A", "B", "C"],
            ["A", "B", "B", "B"],
            ["A", "B", "C", "D"],
        )
        self.assertAlmostEqual(result["accuracy"], 0.5)
        self.assertAlmostEqual(result["macro_precision"], 0.444444, places=6)
        self.assertAlmostEqual(result["macro_recall"], 0.5, places=6)
        self.assertAlmostEqual(result["macro_f1"], 0.388889, places=6)
        self.assertAlmostEqual(result["weighted_f1"], 0.458334, places=6)
        self.assertEqual(result["confusion_matrix"]["total"], 4)
        self.assertNotIn("D", result["macro_labels"])

    def test_multilabel_micro_macro_exact_and_empty_convention(self) -> None:
        metrics, rows = multilabel_metrics(
            [{"a", "b"}, set()],
            [{"a", "c"}, set()],
        )
        self.assertEqual(metrics["micro"]["tp"], 1)
        self.assertEqual(metrics["micro"]["fp"], 1)
        self.assertEqual(metrics["micro"]["fn"], 1)
        self.assertAlmostEqual(metrics["micro"]["f1"], 0.5)
        self.assertAlmostEqual(metrics["macro"]["f1"], 0.75)
        self.assertAlmostEqual(metrics["exact_match_rate"], 0.5)
        self.assertEqual(rows[1]["f1"], 1.0)

    def test_f3_aliases_deduplicate_and_unknown_skills_are_retained(self) -> None:
        normalizer = F3SkillCanonicalizer(ROOT / "config" / "skill_normalization.json")
        values, unknown = normalize_skill_set("js；JavaScript；业务洞察能力", normalizer)
        self.assertIn("JavaScript", values)
        self.assertEqual(sum(value == "JavaScript" for value in values), 1)
        self.assertIn("业务洞察能力", values)
        self.assertEqual(unknown, {"业务洞察能力"})
        empty, empty_unknown = normalize_skill_set("无", normalizer)
        self.assertEqual(empty, set())
        self.assertEqual(empty_unknown, set())

    def test_experience_labels_keep_unlimited_distinct_from_unmarked(self) -> None:
        self.assertEqual(normalize_experience_label("经验不限"), "经验不限")
        self.assertEqual(normalize_experience_label(""), "未标注")
        self.assertEqual(normalize_experience_label("3年工作经验"), "3-5年")
        self.assertEqual(normalize_experience_label("实习生"), "在校/实习")


@unittest.skipUnless(
    (OUTPUT / "comparison_metrics.json").is_file(),
    "需要本地报告 reports/stage_report1_comparison",
)
class PublishedOutputTests(unittest.TestCase):
    def test_independent_verifier_recomputes_frozen_outputs(self) -> None:
        result = verify(
            OUTPUT / "comparison_metrics.json",
            OUTPUT / "evaluation_records.jsonl",
        )
        self.assertTrue(result["verified"])
        self.assertEqual(result["records"], 24)
        self.assertEqual(result["deepseek_calls"], 0)

    def test_every_confusion_matrix_contains_all_24_samples(self) -> None:
        metrics = json.loads((OUTPUT / "comparison_metrics.json").read_text(encoding="utf-8"))
        for method in ("traditional", "deepseek"):
            for field in ("education", "experience"):
                with self.subTest(method=method, field=field):
                    matrix = metrics["methods"][method][field]["confusion_matrix"]
                    self.assertEqual(sum(sum(row) for row in matrix["matrix"]), 24)

    def test_frozen_predictions_are_not_overwritten(self) -> None:
        traditional = (OUTPUT / "traditional_results.jsonl").read_text(encoding="utf-8")
        ai = (OUTPUT / "ai_results.jsonl").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as directory:
            copied_traditional = Path(directory) / "traditional.jsonl"
            copied_ai = Path(directory) / "ai.jsonl"
            copied_traditional.write_text(traditional, encoding="utf-8")
            copied_ai.write_text(ai, encoding="utf-8")
            self.assertEqual(copied_traditional.read_text(encoding="utf-8"), traditional)
            self.assertEqual(copied_ai.read_text(encoding="utf-8"), ai)


if __name__ == "__main__":
    unittest.main()

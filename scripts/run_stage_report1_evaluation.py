from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from experiments.stage_report1_comparison.evaluation import run_evaluation  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Score frozen traditional and DeepSeek predictions against reviewed Ground Truth."
    )
    parser.add_argument("--ground-truth-export", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--traditional", type=Path, required=True)
    parser.add_argument("--ai", type=Path, required=True)
    parser.add_argument(
        "--skill-config",
        type=Path,
        default=ROOT / "config" / "skill_normalization.json",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    metrics = run_evaluation(
        ground_truth_export_path=args.ground_truth_export,
        manifest_path=args.manifest,
        traditional_path=args.traditional,
        ai_path=args.ai,
        skill_config_path=args.skill_config,
        output_directory=args.output,
    )
    summary = {
        "sample_count": metrics["sample_count"],
        "preflight": metrics["preflight"],
        "education_accuracy": {
            method: metrics["methods"][method]["education"]["accuracy"]
            for method in ("traditional", "deepseek")
        },
        "experience_accuracy": {
            method: metrics["methods"][method]["experience"]["accuracy"]
            for method in ("traditional", "deepseek")
        },
        "combined_skill_micro_f1": {
            method: metrics["methods"][method]["skills"]["combined"]["micro"]["f1"]
            for method in ("traditional", "deepseek")
        },
        "deepseek_calls": 0,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

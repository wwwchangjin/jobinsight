from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.services.skill_normalization_service import (  # noqa: E402
    SkillNormalizationInputError,
    run_skill_normalization,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize F2 v2 skills without calling an LLM.")
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "stage_e2_import_test.db")
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "processed" / "boss" / "202611" / "cleaned_jds.jsonl")
    parser.add_argument("--expected-count", type=int, default=74)
    parser.add_argument("--machine-report", type=Path, default=ROOT / "data" / "processed" / "boss" / "202611" / "skill_quality_report.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "stage_f3_skill_quality_report.md")
    args = parser.parse_args()
    try:
        report = run_skill_normalization(
            args.database,
            args.input,
            expected_count=args.expected_count,
            machine_report_path=args.machine_report,
            markdown_report_path=args.report,
        )
    except (SkillNormalizationInputError, OSError, ValueError) as exc:
        print(f"F3 normalization blocked or failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "input": report["input"],
        "output": report["output"],
        "data_protection": report["data_protection"],
        "deepseek_calls": report["deepseek_calls"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

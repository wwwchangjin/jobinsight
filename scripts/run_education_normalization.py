from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.services.education_normalization_service import (  # noqa: E402
    run_education_normalization,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic education normalization.")
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--source", default="boss_zhipin")
    parser.add_argument("--expected-count", type=int, default=None)
    parser.add_argument(
        "--machine-report",
        type=Path,
        default=ROOT / "data" / "processed" / "boss" / "202611" / "education_normalization_report.json",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=ROOT / "reports" / "stage_g2_1_education_normalization.md",
    )
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error(f"database does not exist: {args.database}")
    report = run_education_normalization(
        args.database,
        source=args.source,
        expected_count=args.expected_count,
        machine_report_path=args.machine_report,
        markdown_report_path=args.report,
    )
    print(json.dumps({
        "total_jobs": report["total_jobs"],
        "raw_distinct_labels": report["raw_distinct_labels"],
        "normalized_distribution": report["normalized_distribution"],
        "other_items": len(report["other_items"]),
        "data_protection": report["data_protection"],
        "deepseek_calls": report["deepseek_calls"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

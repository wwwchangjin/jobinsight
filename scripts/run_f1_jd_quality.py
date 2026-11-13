from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import get_source_policy  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.services import run_jd_quality_pipeline  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic quality audit and cleaning for stored full JDs."
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=ROOT / "data" / "stage_e2_import_test.db",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "data" / "processed" / "boss" / "202611",
    )
    parser.add_argument("--source", default="boss_zhipin")
    parser.add_argument(
        "--sync-source-policy",
        action="store_true",
        help="Synchronize config/data_sources.json into this database before the read-only JD pipeline.",
    )
    args = parser.parse_args(argv)

    if args.sync_source_policy:
        policy = get_source_policy(args.source)
        Database(args.database).register_source(policy)

    report = run_jd_quality_pipeline(
        args.database,
        args.output_dir,
        source=args.source,
    )
    print(
        json.dumps(
            {
                "source": report["source"],
                "input_full_jd": report["input"]["full_jd"],
                "output_records": report["output"]["records"],
                "clean": report["output"]["clean"],
                "needs_review": report["output"]["needs_review"],
                "deepseek_calls": report["deepseek_calls"],
                "output_directory": str(args.output_dir.resolve()),
                "jobs_rows_unchanged": report["data_protection"]["jobs_rows_unchanged"],
                "raw_rows_unchanged": report["data_protection"]["raw_rows_unchanged"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

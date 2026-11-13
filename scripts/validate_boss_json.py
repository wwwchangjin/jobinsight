from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.boss_tasks import load_manifest, resolve_output_path  # noqa: E402
from jobinsight.collectors.boss_automation import (  # noqa: E402
    BossExecutionSettings,
    BossLocalExecutionError,
)
from jobinsight.collectors.boss_validation import (  # noqa: E402
    BossPreflightError,
    require_valid_preflight,
    validate_boss_json,
)


def _write_report(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only preflight for existing BOSS list/detail JSON."
    )
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--list", type=Path)
    parser.add_argument("--details", type=Path)
    parser.add_argument("--occupation")
    parser.add_argument("--keyword")
    parser.add_argument("--city")
    parser.add_argument("--planned-details", type=int)
    parser.add_argument(
        "--input-kind", choices=("synthetic", "platform"), default="synthetic"
    )
    parser.add_argument("--output", type=Path, help="Optional machine-readable report")
    args = parser.parse_args(argv)

    try:
        BossExecutionSettings.load().require_existing_json_processing()
        list_path = args.list
        detail_path = args.details
        occupation = args.occupation
        keyword = args.keyword
        city = args.city
        planned = args.planned_details
        if args.manifest:
            if list_path is not None or detail_path is not None:
                raise BossPreflightError("Use --manifest or --list/--details, not both.")
            manifest = load_manifest(args.manifest)
            list_path = resolve_output_path(args.manifest, manifest.list_output)
            detail_path = resolve_output_path(args.manifest, manifest.detail_output)
            occupation = manifest.occupation_category
            keyword = manifest.keyword
            city = manifest.city
            planned = manifest.max_details
        if list_path is None:
            raise BossPreflightError("--manifest or --list is required.")
        report = validate_boss_json(
            list_path,
            detail_path,
            expected_keyword=keyword,
            expected_city=city,
            occupation_category=occupation,
            planned_detail_count=planned,
            require_occupation=args.input_kind == "platform",
        )
        if args.output:
            _write_report(args.output, report)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        require_valid_preflight(report)
        return 0
    except (BossPreflightError, BossLocalExecutionError, ValueError) as exc:
        print(f"BOSS JSON preflight blocked or failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

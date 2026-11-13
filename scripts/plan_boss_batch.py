from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.boss_tasks import (  # noqa: E402
    DEFAULT_MAPPING_PATH,
    DEFAULT_PLAN_ROOT,
    BossTaskConfigurationError,
    create_batch_plan,
    load_manifest,
    resolve_output_path,
    validate_unique_outputs,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create an offline, non-executing BOSS collection plan."
    )
    parser.add_argument("--batch", required=True, help="Batch ID in YYYYMM format")
    parser.add_argument("--city", default="上海")
    parser.add_argument("--city-slug", default="shanghai")
    parser.add_argument("--pages", type=int, default=1)
    parser.add_argument("--max-details", type=int, default=5)
    parser.add_argument("--root", type=Path, default=DEFAULT_PLAN_ROOT)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING_PATH)
    args = parser.parse_args(argv)
    try:
        paths = create_batch_plan(
            batch_id=args.batch,
            city=args.city,
            city_slug=args.city_slug,
            root=args.root,
            mapping_path=args.mapping,
            pages=args.pages,
            max_details=args.max_details,
        )
        validate_unique_outputs(paths)
    except (BossTaskConfigurationError, FileExistsError) as exc:
        print(f"BOSS batch plan was not created: {exc}", file=sys.stderr)
        return 2
    tasks = []
    for path in paths:
        manifest = load_manifest(path)
        tasks.append(
            {
                "task_id": manifest.task_id,
                "keyword": manifest.keyword,
                "occupation_category": manifest.occupation_category,
                "manifest": str(path),
                "list_output": str(resolve_output_path(path, manifest.list_output)),
                "detail_output": str(resolve_output_path(path, manifest.detail_output)),
            }
        )
    print(
        json.dumps(
            {
                "mode": "offline_plan_only",
                "online_collection_executed": False,
                "task_count": len(tasks),
                "tasks": tasks,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

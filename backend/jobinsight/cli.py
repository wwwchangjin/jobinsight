from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from .collectors.boss_zhipin import BossZhipinJSONCollector
from .collectors.boss_automation import (
    BossExecutionSettings,
    BossLocalExecutionError,
    execute_manifest,
    run_boss_batch,
)
from .collectors.boss_tasks import (
    DEFAULT_MAPPING_PATH,
    DEFAULT_PLAN_ROOT,
    BossOccupationMapping,
    BossTaskManifest,
    create_batch_plan,
    embedded_collector_version,
    load_manifest,
    resolve_output_path,
    update_manifest_status,
    validate_unique_outputs,
)
from .collectors.boss_validation import (
    require_valid_preflight,
    validate_boss_json,
)
from .collectors.base import CollectorError
from .config import (
    PROJECT_ROOT,
    ConfigurationError,
    get_database_path,
    get_source_policy,
    load_project_env,
    load_project_settings,
)
from .db import Database
from .database_safety import DatabasePreparationError, prepare_database_for_import
from .models import SourcePolicy
from .pipeline import run_collection


_SETTINGS = load_project_settings()
_BOSS_SETTINGS = (
    _SETTINGS.get("collectors", {}).get("boss_zhipin", {})
    if isinstance(_SETTINGS.get("collectors"), dict)
    else {}
)
EMBEDDED_ROOT = PROJECT_ROOT / str(
    _BOSS_SETTINGS.get("embedded_path", "collectors/boss-zhipin-scraper")
)
EMBEDDED_SCRIPT = EMBEDDED_ROOT / "scripts" / "boss_cdp_raw.py"


def _synthetic_policy() -> SourcePolicy:
    from .collectors.boss_zhipin import SYNTHETIC_POLICY

    return SYNTHETIC_POLICY


def _live_manifest(args: argparse.Namespace) -> tuple[BossTaskManifest, Path | None]:
    manifest_value = getattr(args, "manifest", None)
    if manifest_value:
        path = Path(manifest_value).resolve()
        return load_manifest(path), path
    keyword = str(getattr(args, "keyword", None) or "").strip()
    if not keyword:
        raise ValueError("boss-live requires --manifest or --keyword.")
    mapping = BossOccupationMapping.load()
    entry = mapping.resolve(keyword)
    pages = int(getattr(args, "pages", None) or _BOSS_SETTINGS.get("default_pages", 1))
    max_details = getattr(args, "max_details", None)
    if max_details is None:
        max_details = 5
    output = Path(getattr(args, "output", None) or PROJECT_ROOT / "data" / "raw" / "boss_jobs.json")
    detail_output = Path(
        getattr(args, "detail_output", None)
        or PROJECT_ROOT / "data" / "raw" / "boss_details.json"
    )
    manifest = BossTaskManifest(
        task_id=f"preview-{entry.slug}",
        keyword=entry.keyword,
        occupation_category=entry.occupation_category,
        city=str(getattr(args, "city", None) or _BOSS_SETTINGS.get("default_city", "上海")),
        pages=pages,
        max_details=int(max_details),
        created_at=datetime.now(timezone.utc).astimezone().isoformat(),
        collector_version=embedded_collector_version(),
        list_output=str(output.resolve()),
        detail_output=str(detail_output.resolve()),
        task_status="planned",
    ).validate()
    return manifest, None


def build_live_command(args: argparse.Namespace) -> list[str]:
    manifest, manifest_path = _live_manifest(args)
    list_output = (
        resolve_output_path(manifest_path, manifest.list_output)
        if manifest_path is not None
        else Path(manifest.list_output)
    )
    detail_output = (
        resolve_output_path(manifest_path, manifest.detail_output)
        if manifest_path is not None
        else Path(manifest.detail_output)
    )
    command = [
        sys.executable,
        str(EMBEDDED_SCRIPT),
        "--keyword", manifest.keyword,
        "--city", manifest.city,
        "--pages", str(manifest.pages),
        "--output", str(list_output),
        "--detail-output", str(detail_output),
    ]
    if not getattr(args, "detail", True):
        command.append("--no-detail")
    elif manifest.max_details is not None:
        command.extend(("--max-details", str(manifest.max_details)))
    return command


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _adapt(args: argparse.Namespace) -> int:
    load_project_env()
    BossExecutionSettings.load().require_existing_json_processing()
    synthetic = args.input_kind == "synthetic"
    policy = _synthetic_policy() if synthetic else get_source_policy("boss_zhipin")
    manifest = None
    list_path = Path(args.list).resolve() if args.list else None
    detail_path = Path(args.details).resolve() if args.details else None
    occupation_category = args.occupation
    search_keyword = args.keyword
    planned_details = args.planned_details
    if args.manifest:
        manifest_path = Path(args.manifest).resolve()
        manifest = load_manifest(manifest_path)
        if list_path is not None or detail_path is not None:
            raise ValueError("Use --manifest or --list/--details, not both.")
        list_path = resolve_output_path(manifest_path, manifest.list_output)
        detail_path = resolve_output_path(manifest_path, manifest.detail_output)
        occupation_category = manifest.occupation_category
        search_keyword = manifest.keyword
        planned_details = manifest.max_details
    if list_path is None:
        raise ValueError("boss-adapt requires --manifest or --list.")
    if not synthetic:
        mapping = BossOccupationMapping.load()
        if not occupation_category:
            raise ValueError(
                "Platform BOSS adaptation requires --manifest or --occupation."
            )
        if occupation_category not in mapping.categories:
            raise ValueError(f"Unknown standard occupation: {occupation_category!r}.")
        if search_keyword:
            expected = mapping.resolve(search_keyword)
            if expected.occupation_category != occupation_category:
                raise ValueError(
                    f"Keyword/category conflict: {search_keyword!r} maps to "
                    f"{expected.occupation_category!r}, not {occupation_category!r}."
                )

    preflight = validate_boss_json(
        list_path,
        detail_path,
        expected_keyword=search_keyword if manifest else None,
        expected_city=manifest.city if manifest else None,
        occupation_category=occupation_category,
        planned_detail_count=planned_details,
        require_occupation=not synthetic,
    )
    if args.validation_report:
        _write_json(Path(args.validation_report), preflight)
    print(json.dumps(preflight, ensure_ascii=False, indent=2))
    require_valid_preflight(preflight)
    if args.validate_only:
        return 0

    database_path = Path(args.database) if args.database else get_database_path(synthetic=synthetic)
    if synthetic and database_path.resolve() == get_database_path(synthetic=False).resolve():
        raise ValueError("Synthetic BOSS fixtures cannot be written to the formal JobInsight database.")
    preparation = prepare_database_for_import(database_path)
    print(json.dumps({"database_preparation": preparation}, ensure_ascii=False, indent=2))
    collector = BossZhipinJSONCollector(
        list_path,
        detail_path,
        policy=policy,
        occupation_category=occupation_category,
        search_keyword=search_keyword,
    )
    summary = run_collection(
        collector,
        Database(database_path),
        raw_output=args.raw_output,
        processed_output=args.processed_output,
    )
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
    return 0


def _live(args: argparse.Namespace) -> int:
    load_project_env()
    manifest, manifest_path = _live_manifest(args)
    command = build_live_command(args)
    if not args.execute:
        print("Offline command preview only; no browser or network action was performed.")
        print(
            json.dumps(
                {
                    "task_id": manifest.task_id,
                    "keyword": manifest.keyword,
                    "occupation_category": manifest.occupation_category,
                    "city": manifest.city,
                    "pages": manifest.pages,
                    "max_details": manifest.max_details,
                },
                ensure_ascii=False,
            )
        )
        print(subprocess.list2cmdline(command))
        return 0

    if manifest_path is None:
        raise ValueError("Online execution requires a persisted --manifest.")
    result = execute_manifest(
        manifest_path, detail=args.detail, capture_output=True
    )
    console_output = result.pop("console_output", None)
    if console_output:
        print(console_output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _batch(args: argparse.Namespace) -> int:
    load_project_env()
    database_path = Path(args.database) if args.database else get_database_path()
    report = run_boss_batch(
        batch_id=args.batch,
        database_path=database_path,
        dry_run=args.dry_run,
        validate_only=args.validate_only,
        import_only=args.import_only,
        resume=args.resume,
        limit_tasks=args.limit_tasks,
        report_path=args.report,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["success"] else 2


def _plan(args: argparse.Namespace) -> int:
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
    print(
        json.dumps(
            {
                "mode": "offline_plan_only",
                "online_collection_executed": False,
                "task_count": len(paths),
                "manifests": [str(path) for path in paths],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="JobInsight unified collection task entry")
    subparsers = parser.add_subparsers(dest="command", required=True)

    adapt = subparsers.add_parser("boss-adapt", help="Adapt existing BOSS list/detail JSON offline")
    adapt.add_argument("--manifest", help="BOSS task manifest path")
    adapt.add_argument("--list", help="boss_jobs_*.json path")
    adapt.add_argument("--details", help="boss_details_*.json path")
    adapt.add_argument("--occupation", help="Explicit standard occupation category")
    adapt.add_argument("--keyword", help="Explicit mapped search keyword")
    adapt.add_argument("--planned-details", type=int)
    adapt.add_argument("--input-kind", choices=("synthetic", "platform"), default="synthetic")
    adapt.add_argument("--database")
    adapt.add_argument("--raw-output")
    adapt.add_argument("--processed-output")
    adapt.add_argument("--validate-only", action="store_true")
    adapt.add_argument("--validation-report")
    adapt.set_defaults(handler=_adapt)

    live = subparsers.add_parser("boss-live", help="Preview or run the embedded collector")
    live.add_argument("--manifest", help="Persisted task manifest; required with --execute")
    live.add_argument("--keyword")
    live.add_argument("--city", default=str(_BOSS_SETTINGS.get("default_city", "上海")))
    live.add_argument("--pages", type=int, default=int(_BOSS_SETTINGS.get("default_pages", 1)))
    live.add_argument("--output", default=str(PROJECT_ROOT / "data" / "raw" / "boss_jobs.json"))
    live.add_argument("--detail-output", default=str(PROJECT_ROOT / "data" / "raw" / "boss_details.json"))
    live.add_argument("--detail", action=argparse.BooleanOptionalAction, default=True)
    live.add_argument("--max-details", type=int)
    live.add_argument("--database")
    live.add_argument(
        "--execute",
        action="store_true",
        help="Execute using the separate local BOSS task configuration",
    )
    live.set_defaults(handler=_live)

    batch = subparsers.add_parser(
        "boss-batch", help="Process BOSS manifests sequentially"
    )
    batch.add_argument("--batch", required=True, help="Batch ID in YYYYMM format")
    modes = batch.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Preview task actions")
    modes.add_argument(
        "--validate-only", action="store_true", help="Validate existing JSON only"
    )
    modes.add_argument(
        "--import-only", action="store_true", help="Validate and import existing JSON"
    )
    batch.add_argument("--resume", action="store_true")
    batch.add_argument("--limit-tasks", type=int)
    batch.add_argument("--database")
    batch.add_argument("--report")
    batch.set_defaults(handler=_batch)

    plan = subparsers.add_parser("boss-plan", help="Generate an offline BOSS batch plan")
    plan.add_argument("--batch", required=True, help="Batch ID in YYYYMM format")
    plan.add_argument("--city", default="上海")
    plan.add_argument("--city-slug", default="shanghai")
    plan.add_argument("--pages", type=int, default=1)
    plan.add_argument("--max-details", type=int, default=5)
    plan.add_argument("--root", type=Path, default=DEFAULT_PLAN_ROOT)
    plan.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING_PATH)
    plan.set_defaults(handler=_plan)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if getattr(args, "pages", 1) < 1:
        parser.error("--pages must be positive")
    if getattr(args, "max_details", None) is not None and args.max_details < 1:
        parser.error("--max-details must be positive")
    if getattr(args, "planned_details", None) is not None and args.planned_details < 0:
        parser.error("--planned-details cannot be negative")
    return int(args.handler(args))


def entrypoint() -> int:
    try:
        return main()
    except (
        CollectorError,
        ConfigurationError,
        DatabasePreparationError,
        FileExistsError,
        BossLocalExecutionError,
        RuntimeError,
        ValueError,
    ) as exc:
        print(f"Collection task stopped: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(entrypoint())

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from jobinsight.config import PROJECT_ROOT, get_source_policy
from jobinsight.database_safety import prepare_database_for_import
from jobinsight.db import Database
from jobinsight.pipeline import run_collection

from .boss_tasks import (
    DEFAULT_PLAN_ROOT,
    BossTaskManifest,
    load_manifest,
    resolve_output_path,
    update_manifest_status,
    validate_unique_outputs,
)
from .boss_validation import require_valid_preflight, validate_boss_json
from .boss_zhipin import BossZhipinJSONCollector


DEFAULT_EXECUTION_CONFIG = PROJECT_ROOT / "config" / "boss_execution.json"
EMBEDDED_ROOT = PROJECT_ROOT / "collectors" / "boss-zhipin-scraper"
EMBEDDED_SCRIPT = EMBEDDED_ROOT / "scripts" / "boss_cdp_raw.py"
ACCESS_RESTRICTION_PATTERNS = (
    re.compile(r"(?:HTTP\s*)?(?:403|429)(?!\d)", re.I),
    re.compile(r"验证码|访问限制|访问过于频繁|风控|登录失效|未检测到.*登录"),
    re.compile(r"captcha|forbidden|too many requests|rate limit", re.I),
)


class BossLocalExecutionError(RuntimeError):
    """Local BOSS task execution configuration rejected an operation."""


class BossCollectorExecutionError(RuntimeError):
    """The embedded collector failed without a recognized access restriction."""


class BossAccessRestrictionError(BossCollectorExecutionError):
    """The platform or login state explicitly stopped the online operation."""


@dataclass(frozen=True, slots=True)
class BossExecutionSettings:
    local_execution_enabled: bool
    existing_json_processing_enabled: bool
    sequential_execution_only: bool
    overwrite_existing_outputs: bool
    stop_on_access_restriction: bool

    @classmethod
    def load(
        cls, path: str | Path = DEFAULT_EXECUTION_CONFIG
    ) -> "BossExecutionSettings":
        source = Path(path)
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except OSError as exc:
            raise BossLocalExecutionError(
                f"BOSS local execution config cannot be read: {source}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BossLocalExecutionError(
                f"BOSS local execution config is invalid JSON: {source}"
            ) from exc
        if not isinstance(payload, dict):
            raise BossLocalExecutionError(
                "BOSS local execution config must be a JSON object."
            )
        settings = cls(
            local_execution_enabled=bool(payload.get("local_execution_enabled")),
            existing_json_processing_enabled=bool(
                payload.get("existing_json_processing_enabled")
            ),
            sequential_execution_only=bool(payload.get("sequential_execution_only")),
            overwrite_existing_outputs=bool(payload.get("overwrite_existing_outputs")),
            stop_on_access_restriction=bool(
                payload.get("stop_on_access_restriction", True)
            ),
        )
        if not settings.sequential_execution_only:
            raise BossLocalExecutionError(
                "Only sequential BOSS task execution is supported."
            )
        if settings.overwrite_existing_outputs:
            raise BossLocalExecutionError(
                "Overwriting existing BOSS outputs is not supported."
            )
        return settings

    def require_live_execution(self) -> None:
        if not self.local_execution_enabled:
            raise BossLocalExecutionError(
                "Local BOSS task execution is disabled in config/boss_execution.json."
            )

    def require_existing_json_processing(self) -> None:
        if not self.existing_json_processing_enabled:
            raise BossLocalExecutionError(
                "Existing BOSS JSON processing is disabled in config/boss_execution.json."
            )


def build_manifest_command(
    manifest_path: str | Path,
    *,
    python_executable: str = sys.executable,
    detail: bool = True,
) -> list[str]:
    source = Path(manifest_path).resolve()
    manifest = load_manifest(source)
    command = [
        python_executable,
        str(EMBEDDED_SCRIPT),
        "--keyword",
        manifest.keyword,
        "--city",
        manifest.city,
        "--pages",
        str(manifest.pages),
        "--output",
        str(resolve_output_path(source, manifest.list_output)),
        "--detail-output",
        str(resolve_output_path(source, manifest.detail_output)),
    ]
    if detail:
        command.extend(("--max-details", str(manifest.max_details)))
    else:
        command.append("--no-detail")
    return command


def is_access_restriction(message: str) -> bool:
    return any(pattern.search(message or "") for pattern in ACCESS_RESTRICTION_PATTERNS)


def _access_restriction_reason(message: str) -> str:
    text = message or ""
    if re.search(r"(?:HTTP\s*)?429(?!\d)", text, re.I):
        return "HTTP 429 rate limit"
    if re.search(r"(?:HTTP\s*)?403(?!\d)", text, re.I):
        return "HTTP 403 forbidden"
    if re.search(r"验证码|captcha", text, re.I):
        return "captcha or verification required"
    if re.search(r"登录失效|未检测到.*登录", text):
        return "login state unavailable"
    return "platform access restriction"


def execute_manifest(
    manifest_path: str | Path,
    *,
    settings: BossExecutionSettings | None = None,
    detail: bool = True,
    capture_output: bool = False,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    execution = settings or BossExecutionSettings.load()
    execution.require_live_execution()
    source = Path(manifest_path).resolve()
    manifest = load_manifest(source)
    list_output = resolve_output_path(source, manifest.list_output)
    detail_output = resolve_output_path(source, manifest.detail_output)
    if list_output.exists() or detail_output.exists():
        raise FileExistsError(
            "Refusing to overwrite an existing BOSS task output; existing files "
            "must be validated or imported instead."
        )
    command = build_manifest_command(source, detail=detail)
    update_manifest_status(source, "running")
    run_kwargs: dict[str, Any] = {
        "cwd": EMBEDDED_ROOT,
        "check": False,
    }
    if capture_output:
        run_kwargs.update(capture_output=True, text=True, errors="replace")
    try:
        result = (runner or subprocess.run)(command, **run_kwargs)
        output = "\n".join(
            value
            for value in (
                str(getattr(result, "stdout", "") or ""),
                str(getattr(result, "stderr", "") or ""),
            )
            if value
        )
        return_code = int(getattr(result, "returncode", 0))
        if return_code != 0:
            if is_access_restriction(output):
                raise BossAccessRestrictionError(
                    f"Embedded collector stopped: {_access_restriction_reason(output)} "
                    f"(exit code {return_code}); no bypass was attempted."
                )
            raise BossCollectorExecutionError(
                f"Embedded collector exited with code {return_code}."
            )
        if not list_output.is_file():
            raise BossCollectorExecutionError(
                "Embedded collector returned success but did not create jobs.json."
            )
        update_manifest_status(source, "success")
        return {
            "task_id": manifest.task_id,
            "status": "success",
            "return_code": return_code,
            "console_output": output,
            "list_output": str(list_output),
            "detail_output": str(detail_output),
        }
    except Exception:
        update_manifest_status(source, "failed")
        raise


def discover_batch_manifests(
    batch_id: str,
    *,
    root: str | Path = DEFAULT_PLAN_ROOT,
) -> list[Path]:
    if not re.fullmatch(r"\d{6}", batch_id):
        raise ValueError("--batch must use YYYYMM format.")
    batch_root = Path(root).resolve() / batch_id
    paths = sorted(batch_root.glob("*/manifest.json"))
    if not paths:
        raise FileNotFoundError(f"No BOSS manifests found for batch {batch_id}.")
    for path in paths:
        load_manifest(path)
    validate_unique_outputs(paths)
    return paths


def _quality_summary(preflight: dict[str, Any]) -> dict[str, Any]:
    return {
        "valid": bool(preflight.get("valid")),
        "list": preflight.get("list"),
        "details": preflight.get("details"),
        "sensitive": preflight.get("sensitive"),
        "detail_audit_counts": {
            "planned": len(
                preflight.get("detail_audit", {}).get(
                    "planned_detail_job_ids", []
                )
            ),
            "returned": len(
                preflight.get("detail_audit", {}).get(
                    "returned_detail_job_ids", []
                )
            ),
            "missing": len(
                preflight.get("detail_audit", {}).get(
                    "missing_planned_detail_job_ids", []
                )
            ),
            "attempted_count": preflight.get("detail_audit", {}).get(
                "attempted_count"
            ),
            "attempted_count_status": preflight.get("detail_audit", {}).get(
                "attempted_count_status"
            ),
        },
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def run_boss_batch(
    *,
    batch_id: str,
    database_path: str | Path,
    root: str | Path = DEFAULT_PLAN_ROOT,
    dry_run: bool = False,
    validate_only: bool = False,
    import_only: bool = False,
    resume: bool = False,
    limit_tasks: int | None = None,
    report_path: str | Path | None = None,
    settings: BossExecutionSettings | None = None,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    selected_modes = sum((dry_run, validate_only, import_only))
    if selected_modes > 1:
        raise ValueError("--dry-run, --validate-only and --import-only are exclusive.")
    if limit_tasks is not None and limit_tasks < 1:
        raise ValueError("--limit-tasks must be positive.")

    execution = settings or BossExecutionSettings.load()
    paths = discover_batch_manifests(batch_id, root=root)
    if limit_tasks is not None:
        paths = paths[:limit_tasks]
    policy = get_source_policy("boss_zhipin")
    mode = (
        "dry_run"
        if dry_run
        else "validate_only"
        if validate_only
        else "import_only"
        if import_only
        else "collect_validate_import"
    )
    report: dict[str, Any] = {
        "batch": batch_id,
        "mode": mode,
        "started_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "sequential_execution": True,
        "source_metadata": {
            "name": policy.name,
            "license_status": policy.license_status,
            "collection_allowed": policy.collection_allowed,
            "llm_processing_allowed": policy.llm_processing_allowed,
            "display_allowed": policy.display_allowed,
            "dataset_type": policy.dataset_type,
        },
        "database_preparation": None,
        "online_halted": False,
        "tasks": [],
    }
    database_prepared = False
    online_halted = False

    for manifest_path in paths:
        manifest = load_manifest(manifest_path)
        list_path = resolve_output_path(manifest_path, manifest.list_output)
        detail_path = resolve_output_path(manifest_path, manifest.detail_output)
        list_exists = list_path.is_file()
        detail_exists = detail_path.is_file()
        task: dict[str, Any] = {
            "task_id": manifest.task_id,
            "keyword": manifest.keyword,
            "occupation_category": manifest.occupation_category,
            "city": manifest.city,
            "manifest_status": manifest.task_status,
            "list_exists": list_exists,
            "detail_exists": detail_exists,
            "status": "pending",
            "action": None,
            "quality": None,
            "import_summary": None,
            "error_type": None,
            "error_message": None,
        }
        report["tasks"].append(task)

        if dry_run:
            if list_exists:
                task.update(status="planned", action="validate_existing_then_import")
            elif detail_exists:
                task.update(status="blocked", action="orphan_detail_output")
            elif manifest.task_status in {"running", "failed"} and not resume:
                task.update(status="skipped", action="resume_required")
            else:
                task.update(status="planned", action="collect_then_validate_then_import")
            continue

        if detail_exists and not list_exists:
            task.update(
                status="failed",
                action="none",
                error_type="OrphanTaskOutput",
                error_message="details.json exists without jobs.json; no overwrite attempted.",
            )
            continue

        if not list_exists:
            if validate_only or import_only:
                task.update(status="skipped", action="no_existing_json")
                continue
            if online_halted:
                task.update(status="skipped", action="online_halted_after_access_restriction")
                continue
            if manifest.task_status in {"running", "failed"} and not resume:
                task.update(status="skipped", action="resume_required")
                continue
            if manifest.task_status == "success" and not resume:
                task.update(
                    status="failed",
                    action="none",
                    error_type="MissingTaskOutput",
                    error_message="Manifest is successful but jobs.json is missing; use --resume after review.",
                )
                continue
            task["action"] = "collect_then_validate_then_import"
            try:
                result = execute_manifest(
                    manifest_path,
                    settings=execution,
                    capture_output=True,
                    runner=runner,
                )
                list_exists = list_path.is_file()
                detail_exists = detail_path.is_file()
                task["list_exists"] = list_exists
                task["detail_exists"] = detail_exists
            except BossAccessRestrictionError as exc:
                task.update(
                    status="failed",
                    error_type=exc.__class__.__name__,
                    error_message=str(exc),
                )
                if execution.stop_on_access_restriction:
                    online_halted = True
                    report["online_halted"] = True
                continue
            except Exception as exc:
                task.update(
                    status="failed",
                    error_type=exc.__class__.__name__,
                    error_message=str(exc),
                )
                continue
        else:
            task["action"] = (
                "validate_existing" if validate_only else "validate_and_import_existing"
            )

        try:
            execution.require_existing_json_processing()
            preflight = validate_boss_json(
                list_path,
                detail_path if detail_exists else None,
                expected_keyword=manifest.keyword,
                expected_city=manifest.city,
                occupation_category=manifest.occupation_category,
                planned_detail_count=manifest.max_details,
                require_occupation=True,
            )
            task["quality"] = _quality_summary(preflight)
            require_valid_preflight(preflight)
            if validate_only:
                task["status"] = "validated"
                continue

            if not database_prepared:
                report["database_preparation"] = prepare_database_for_import(
                    database_path
                )
                database_prepared = True
            collector = BossZhipinJSONCollector(
                list_path,
                detail_path if detail_exists else None,
                policy=policy,
                occupation_category=manifest.occupation_category,
                search_keyword=manifest.keyword,
            )
            summary = run_collection(collector, Database(database_path))
            task["import_summary"] = summary.as_dict()
            task["status"] = "imported"
            update_manifest_status(manifest_path, "success")
        except Exception as exc:
            task.update(
                status="failed",
                error_type=exc.__class__.__name__,
                error_message=str(exc),
            )

    counts: dict[str, int] = {}
    for task in report["tasks"]:
        status = str(task["status"])
        counts[status] = counts.get(status, 0) + 1
    report["counts"] = counts
    report["success"] = not any(
        task["status"] in {"failed", "blocked"} for task in report["tasks"]
    )
    report["finished_at"] = datetime.now(timezone.utc).astimezone().isoformat()
    if report_path is not None:
        _write_json(Path(report_path), report)
    return report


__all__ = [
    "BossAccessRestrictionError",
    "BossCollectorExecutionError",
    "BossExecutionSettings",
    "BossLocalExecutionError",
    "DEFAULT_EXECUTION_CONFIG",
    "build_manifest_command",
    "discover_batch_manifests",
    "execute_manifest",
    "is_access_restriction",
    "run_boss_batch",
]

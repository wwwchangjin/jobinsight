from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import load_project_env, load_project_settings  # noqa: E402
from jobinsight.llm import (  # noqa: E402
    DeepSeekClient,
    JobExtractor,
    MissingAPIKeyError,
    SYSTEM_PROMPT_V2,
)
from jobinsight.services import (  # noqa: E402
    CleanedJDInputError,
    LLMProcessingPolicyError,
    build_cleaned_extraction_plan,
    run_cleaned_extractions,
)


def _configured_model(explicit: str | None) -> str:
    if explicit:
        return explicit
    environment = os.getenv("DEEPSEEK_MODEL", "").strip()
    if environment:
        return environment
    settings = load_project_settings()
    llm = settings.get("llm", {})
    deepseek = llm.get("deepseek", {}) if isinstance(llm, dict) else {}
    return str(deepseek.get("model") or "deepseek-chat")


def _write_result(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _extractor_for_prompt(client: DeepSeekClient, prompt_version: str) -> JobExtractor:
    if prompt_version == "stage_f2_real_v2":
        return JobExtractor(
            client,
            system_prompt=SYSTEM_PROMPT_V2,
            include_job_title=False,
            skill_policy="v2",
        )
    return JobExtractor(client)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract only F1-cleaned BOSS JDs; raw JD fallback is forbidden."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=ROOT / "data" / "processed" / "boss" / "202611" / "cleaned_jds.jsonl",
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=ROOT / "data" / "stage_e2_import_test.db",
    )
    parser.add_argument("--source", default="boss_zhipin")
    parser.add_argument("--model")
    parser.add_argument("--prompt-version", default="stage_f2_real_v1")
    parser.add_argument(
        "--all-clean",
        action="store_true",
        help="Select every clean record. Omit for the deterministic eight-occupation pilot.",
    )
    parser.add_argument("--no-retry-failed", action="store_true")
    parser.add_argument("--result", type=Path)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--dry-run", action="store_true")
    action.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)

    load_project_env()
    model = _configured_model(args.model)
    mode = "all_clean" if args.all_clean else "pilot"
    try:
        plan = build_cleaned_extraction_plan(
            args.input,
            args.database,
            source=args.source,
            model_requested=model,
            prompt_version=args.prompt_version,
            mode=mode,
        )
        if args.dry_run:
            payload: dict[str, object] = {
                "dry_run": True,
                "model_calls": 0,
                "database_writes": 0,
                "plan": plan.as_dict(),
            }
        else:
            client = DeepSeekClient(model=model)
            summary = run_cleaned_extractions(
                args.input,
                args.database,
                _extractor_for_prompt(client, args.prompt_version),
                source=args.source,
                model_requested=model,
                prompt_version=args.prompt_version,
                mode=mode,
                retry_failed=not args.no_retry_failed,
            )
            payload = {
                "dry_run": False,
                "plan": plan.as_dict(),
                "summary": summary.as_dict(),
            }
    except (
        CleanedJDInputError,
        LLMProcessingPolicyError,
        MissingAPIKeyError,
        ValueError,
    ) as exc:
        print(f"F2 extraction blocked or failed: {exc}", file=sys.stderr)
        return 2

    if args.result:
        _write_result(args.result, payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if args.execute and payload["summary"]["failed"]:  # type: ignore[index]
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

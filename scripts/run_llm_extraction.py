from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import load_project_env, load_project_settings  # noqa: E402
from jobinsight.llm import (  # noqa: E402
    DeepSeekClient,
    JobExtractor,
    MissingAPIKeyError,
)


DEFAULT_INPUT = ROOT / "data" / "synthetic" / "stage_b_job_jds.json"
DEFAULT_OUTPUT_DIR = ROOT / "results" / "llm_extraction"


class BatchInputError(ValueError):
    pass


def _load_synthetic_jobs(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BatchInputError(f"Cannot read input file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise BatchInputError(f"Input file is invalid JSON: {path}") from exc
    if not isinstance(payload, dict) or payload.get("fixture_kind") != "synthetic":
        raise BatchInputError(
            "Stage B runner accepts only files explicitly marked fixture_kind=synthetic."
        )
    jobs = payload.get("jobs")
    if not isinstance(jobs, list) or not all(isinstance(job, dict) for job in jobs):
        raise BatchInputError("Synthetic input must contain a jobs array of objects.")
    return jobs, payload


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(path)


def _parser() -> argparse.ArgumentParser:
    settings = load_project_settings()
    llm = settings.get("llm", {})
    deepseek = llm.get("deepseek", {}) if isinstance(llm, dict) else {}
    parser = argparse.ArgumentParser(
        description="Extract structured fields from explicitly synthetic JDs with DeepSeek."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--limit", type=int, help="Process at most this many synthetic JDs")
    parser.add_argument("--model", default=deepseek.get("model", "deepseek-chat"))
    parser.add_argument("--timeout", type=float, default=deepseek.get("timeout_seconds", 60))
    parser.add_argument("--max-retries", type=int, default=deepseek.get("max_retries", 2))
    parser.add_argument("--max-tokens", type=int, default=deepseek.get("max_tokens", 1200))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.limit is not None and args.limit < 1:
        raise BatchInputError("--limit must be positive.")
    load_project_env()
    jobs, source = _load_synthetic_jobs(args.input)
    if args.limit is not None:
        jobs = jobs[: args.limit]
    output = args.output or (
        DEFAULT_OUTPUT_DIR
        / f"stage_b_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    )
    try:
        client = DeepSeekClient(
            model=args.model,
            timeout_seconds=args.timeout,
            max_retries=args.max_retries,
        )
    except MissingAPIKeyError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    extractor = JobExtractor(client, max_tokens=args.max_tokens)

    started_at = datetime.now(timezone.utc)
    started_clock = time.perf_counter()
    results: list[dict[str, Any]] = []
    succeeded = 0
    failed = 0
    usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    for index, job in enumerate(jobs, start=1):
        job_id = str(job.get("job_id") or "")
        print(f"[{index}/{len(jobs)}] {job_id}")
        try:
            extracted = extractor.extract(
                job_id=job_id,
                job_title=str(job.get("job_title") or ""),
                job_description=str(job.get("job_description") or ""),
                input_quality=str(job.get("input_quality") or "unknown"),
            )
        except Exception as exc:  # Isolate each item so one failure does not abort the batch.
            failed += 1
            results.append(
                {
                    "job_id": job_id,
                    "status": "failed",
                    "error_type": exc.__class__.__name__,
                    "error_message": str(exc),
                }
            )
            print(f"  failed: {exc.__class__.__name__}: {exc}")
            continue
        succeeded += 1
        item = extracted.as_dict()
        for key in usage:
            usage[key] += item["usage"][key]
        results.append({"status": "success", **item})
        print(f"  success: {item['usage']['total_tokens']} tokens")

    elapsed = round(time.perf_counter() - started_clock, 3)
    report = {
        "fixture_kind": "synthetic",
        "source_dataset": source.get("dataset_name"),
        "input_file": str(args.input),
        "model_requested": args.model,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed,
        "summary": {
            "attempted": len(jobs),
            "succeeded": succeeded,
            "failed": failed,
            "usage": usage,
        },
        "results": results,
    }
    _atomic_json(output, report)
    print(
        json.dumps(
            {"output": str(output), **report["summary"], "elapsed_seconds": elapsed},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BatchInputError as exc:
        print(f"Batch input error: {exc}", file=sys.stderr)
        raise SystemExit(2)

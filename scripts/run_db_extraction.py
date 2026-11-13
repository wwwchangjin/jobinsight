from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import get_database_path, load_project_env  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.llm import DeepSeekClient, JobExtractor, MissingAPIKeyError  # noqa: E402
from jobinsight.services import LLMProcessingPolicyError, run_pending_extractions  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract authorized full JDs from SQLite.")
    parser.add_argument("--database", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--model", default="deepseek-chat")
    parser.add_argument("--prompt-version", default="job_extractor_v1")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--no-retry-failed", action="store_true")
    args = parser.parse_args()
    load_project_env()
    try:
        client = DeepSeekClient(model=args.model)
        summary = run_pending_extractions(
            Database(args.database or get_database_path()),
            JobExtractor(client),
            source=args.source,
            model_requested=args.model,
            prompt_version=args.prompt_version,
            limit=args.limit,
            retry_failed=not args.no_retry_failed,
        )
    except (MissingAPIKeyError, LLMProcessingPolicyError, ValueError) as exc:
        print(f"Extraction blocked or failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
    return 0 if summary.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.boss_zhipin import BossZhipinJSONCollector  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.llm import DeepSeekResponse, JobExtractor, TokenUsage  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402
from jobinsight.services import run_pending_extractions  # noqa: E402


LIST_PATH = ROOT / "data" / "synthetic" / "stage_c_boss_jobs.json"
DETAIL_PATH = ROOT / "data" / "synthetic" / "stage_c_boss_details.json"
EXPECTED_PATH = ROOT / "data" / "synthetic" / "stage_c_expected_extractions.json"
DEFAULT_DB = ROOT / "data" / "stage_c_demo.db"


class SyntheticFixtureClient:
    """Offline JSON chat fixture used only to build the clearly labeled demo DB."""

    def __init__(self, expected_path: Path = EXPECTED_PATH) -> None:
        payload = json.loads(expected_path.read_text(encoding="utf-8"))
        if payload.get("fixture_kind") != "synthetic_expected_extractions":
            raise ValueError("Expected extraction fixture is not marked synthetic.")
        self.items = payload["items"]

    def chat_json(self, messages, *, max_tokens=1200):
        user_text = messages[-1]["content"]
        request = json.loads(user_text.split("\n", 1)[1])
        expected = self.items[request["job_title"]]
        return DeepSeekResponse(
            content=json.dumps(expected, ensure_ascii=False),
            model="synthetic-fixture-model",
            usage=TokenUsage(),
            request_id=None,
        )


def build_demo(database_path: Path) -> dict[str, object]:
    database = Database(database_path)
    collection = run_collection(
        BossZhipinJSONCollector(LIST_PATH, DETAIL_PATH),
        database,
    )
    extraction = run_pending_extractions(
        database,
        JobExtractor(SyntheticFixtureClient()),
        source="boss_zhipin_synthetic",
        model_requested="synthetic-fixture-model",
        prompt_version="stage_c_demo_v1",
    )
    with database.connect() as connection:
        counts = {
            "jobs": int(connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]),
            "full_jd": int(
                connection.execute(
                    "SELECT COUNT(*) FROM jobs WHERE detail_status='full_jd'"
                ).fetchone()[0]
            ),
            "extractions": int(
                connection.execute(
                    "SELECT COUNT(*) FROM job_extractions WHERE status='success'"
                ).fetchone()[0]
            ),
        }
    return {
        "database": str(database_path),
        "dataset_type": "synthetic_demo",
        "collection": collection.as_dict(),
        "extraction": extraction.as_dict(),
        "counts": counts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Stage C synthetic demo database.")
    parser.add_argument("--database", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    print(json.dumps(build_demo(args.database), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

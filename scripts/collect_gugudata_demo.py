from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.gugudata import GuGuDataDemoCollector  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402


def main() -> None:
    shanghai_time = timezone(timedelta(hours=8), name="Asia/Shanghai")
    date_stamp = datetime.now(shanghai_time).strftime("%Y%m%d")
    summary = run_collection(
        GuGuDataDemoCollector(),
        Database(ROOT / "data" / "jobinsight.db"),
        max_pages=1,
        raw_output=ROOT / "data" / "raw" / f"gugudata_demo_{date_stamp}.json",
        processed_output=ROOT / "data" / "processed" / f"gugudata_demo_{date_stamp}.json",
    )
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


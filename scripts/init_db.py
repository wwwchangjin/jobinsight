from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.db import Database  # noqa: E402
from jobinsight.models import SourcePolicy  # noqa: E402


def main() -> None:
    database = Database(ROOT / "data" / "jobinsight.db")
    database.initialize()
    with (ROOT / "config" / "data_sources.json").open("r", encoding="utf-8") as handle:
        for item in json.load(handle):
            database.register_source(SourcePolicy(**item))
    print(json.dumps(database.counts(), ensure_ascii=False))


if __name__ == "__main__":
    main()


from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.config import get_source_policy  # noqa: E402
from jobinsight.db import Database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Synchronize one configured source policy into an existing database."
    )
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--source", required=True)
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error(f"database does not exist: {args.database}")
    database = Database(args.database)
    database.initialize()
    database.register_source(get_source_policy(args.source))
    print(f"Synchronized source policy {args.source!r} into {args.database}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

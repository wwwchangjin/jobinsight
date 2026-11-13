from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.collectors.importer import AuthorizedFileCollector  # noqa: E402
from jobinsight.db import Database  # noqa: E402
from jobinsight.pipeline import run_collection  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import an authorized CSV/JSON recruitment dataset."
    )
    parser.add_argument("path", type=Path)
    parser.add_argument("--source-name", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument("--license-name", required=True)
    parser.add_argument("--license-url", required=True)
    parser.add_argument(
        "--license-status",
        choices=("confirmed", "authorized"),
        default="confirmed",
    )
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "jobinsight.db")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    collector = AuthorizedFileCollector(
        args.path,
        source_name=args.source_name,
        source_url=args.source_url,
        license_name=args.license_name,
        license_url=args.license_url,
        license_status=args.license_status,
    )
    summary = run_collection(collector, Database(args.database), max_pages=1)
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


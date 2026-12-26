"""Explicit, potentially billable indexing of displayable and AI-authorized jobs."""
import argparse
from pathlib import Path

from jobinsight.career.search import build_index
from jobinsight.career.store import Problem, Store
from jobinsight.config import load_project_env
from jobinsight.db import Database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--allow-paid-requests", action="store_true", required=True)
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error("Database not found")
    load_project_env()
    try:
        count = build_index(Store(Database(args.database.resolve())))
    except Problem as exc:
        parser.error(exc.code)
    print(f"Indexed {count} jobs.")


if __name__ == "__main__":
    main()

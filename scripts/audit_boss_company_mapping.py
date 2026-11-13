from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


COMPANY_PATH_TOKENS = ("company", "brand", "boss", "name")


def _records(payload: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    value = payload
    if isinstance(payload, dict):
        value = next((payload[key] for key in keys if key in payload), None)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"Expected record array or one of {keys!r}.")
    return value


def _present(value: Any) -> bool:
    return value is not None and (
        not isinstance(value, str) or bool(value.strip())
    )


def _leaf_values(value: Any, prefix: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield from _leaf_values(item, path)
    elif isinstance(value, list):
        path = f"{prefix}[]"
        for item in value:
            yield from _leaf_values(item, path)
    else:
        yield prefix, value


def _candidate_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for record in records:
        present_paths = {
            path
            for path, value in _leaf_values(record)
            if _present(value)
            and any(token in path.casefold() for token in COMPANY_PATH_TOKENS)
        }
        counts.update(present_paths)
    return dict(sorted(counts.items()))


def _database_counts(path: Path) -> dict[str, int]:
    connection = sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True
    )
    try:
        jobs = connection.execute(
            """
            SELECT COUNT(*),
                   COUNT(NULLIF(TRIM(company_name), '')),
                   SUM(CASE WHEN detail_status='full_jd' THEN 1 ELSE 0 END),
                   SUM(CASE WHEN detail_status='list_only' THEN 1 ELSE 0 END)
            FROM jobs WHERE source='boss_zhipin'
            """
        ).fetchone()
        duplicate_groups = connection.execute(
            """
            SELECT COUNT(*) FROM (
                SELECT source, job_id FROM jobs
                GROUP BY source, job_id HAVING COUNT(*) > 1
            )
            """
        ).fetchone()[0]
        return {
            "jobs": int(jobs[0] or 0),
            "company_name_nonempty": int(jobs[1] or 0),
            "full_jd": int(jobs[2] or 0),
            "list_only": int(jobs[3] or 0),
            "raw_jobs": int(
                connection.execute("SELECT COUNT(*) FROM raw_jobs").fetchone()[0]
            ),
            "job_extractions": int(
                connection.execute("SELECT COUNT(*) FROM job_extractions").fetchone()[0]
            ),
            "duplicate_source_job_groups": int(duplicate_groups or 0),
            "software_development_jobs": int(
                connection.execute(
                    "SELECT COUNT(*) FROM jobs WHERE occupation_category='软件开发'"
                ).fetchone()[0]
            ),
            "boss_zhipin_jobs": int(
                connection.execute(
                    "SELECT COUNT(*) FROM jobs WHERE source='boss_zhipin'"
                ).fetchone()[0]
            ),
        }
    finally:
        connection.close()


def audit_company_mapping(
    list_path: str | Path,
    detail_path: str | Path,
    database_path: str | Path,
) -> dict[str, Any]:
    list_payload = json.loads(Path(list_path).read_text(encoding="utf-8"))
    detail_payload = json.loads(Path(detail_path).read_text(encoding="utf-8"))
    jobs = _records(list_payload, ("jobs",))
    details = _records(detail_payload, ("details", "jobs"))
    list_by_id = {
        str(row.get("job_id") or "").strip(): row
        for row in jobs
        if str(row.get("job_id") or "").strip()
    }
    matched_details = [
        detail
        for detail in details
        if str(detail.get("job_id") or "").strip() in list_by_id
    ]
    company_matches = sum(
        _present(detail.get("company"))
        and detail.get("company")
        == list_by_id[str(detail.get("job_id") or "").strip()].get("boss_name")
        for detail in matched_details
    )
    salary_sources = Counter(
        str(row.get("salary_source") or "missing") for row in jobs
    )
    return {
        "values_redacted": True,
        "list_record_count": len(jobs),
        "detail_record_count": len(details),
        "list_candidate_path_nonempty": _candidate_counts(jobs),
        "detail_candidate_path_nonempty": _candidate_counts(details),
        "detail_job_id_matches": len(matched_details),
        "detail_company_equals_list_boss_name": company_matches,
        "salary_source_counts": dict(sorted(salary_sources.items())),
        "database_snapshot": _database_counts(Path(database_path)),
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Redacted audit of BOSS company-name field coverage."
    )
    parser.add_argument("--list", required=True, type=Path)
    parser.add_argument("--details", required=True, type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = audit_company_mapping(args.list, args.details, args.database)
    if args.output:
        _write_json(args.output, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

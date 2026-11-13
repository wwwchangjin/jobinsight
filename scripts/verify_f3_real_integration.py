from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


PROTECTED_TABLES = ("jobs", "raw_jobs", "job_extractions")


def _rows(path: Path, table: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as connection:
        columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
        order = "id" if "id" in columns else columns[0]
        return connection.execute(f'SELECT * FROM "{table}" ORDER BY "{order}"').fetchall()


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only F3 real-data integration verification.")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    if not args.database.is_file():
        parser.error(f"database does not exist: {args.database}")
    if args.backup and not args.backup.is_file():
        parser.error(f"backup does not exist: {args.backup}")

    with closing(sqlite3.connect(args.database)) as connection:
        connection.row_factory = sqlite3.Row
        summary = {
            "database": str(args.database.resolve()),
            "integrity_check": connection.execute("PRAGMA integrity_check").fetchone()[0],
            "foreign_key_violations": len(connection.execute("PRAGMA foreign_key_check").fetchall()),
            "jobs": connection.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            "full_jd": connection.execute("SELECT COUNT(*) FROM jobs WHERE detail_status='full_jd'").fetchone()[0],
            "list_only": connection.execute("SELECT COUNT(*) FROM jobs WHERE detail_status='list_only'").fetchone()[0],
            "raw_jobs": connection.execute("SELECT COUNT(*) FROM raw_jobs").fetchone()[0],
            "occupations": connection.execute("SELECT COUNT(DISTINCT occupation_category) FROM jobs").fetchone()[0],
            "f1_cleaned_rows": connection.execute("SELECT COUNT(*) FROM cleaned_job_descriptions WHERE cleaning_status='clean'").fetchone()[0],
            "normalized_education_rows": connection.execute(
                "SELECT COUNT(*) FROM normalized_education "
                "WHERE normalization_version='stage_g2_1_education_v1'"
            ).fetchone()[0],
            "normalized_education_distribution": {
                row["education_normalized"]: row["count"]
                for row in connection.execute(
                    "SELECT education_normalized,COUNT(*) AS count "
                    "FROM normalized_education "
                    "WHERE normalization_version='stage_g2_1_education_v1' "
                    "GROUP BY education_normalized"
                )
            },
            "f2_v2_success": connection.execute(
                "SELECT COUNT(*) FROM job_extractions WHERE source='boss_zhipin' "
                "AND prompt_version='stage_f2_real_v2' AND status='success'"
            ).fetchone()[0],
            "f3_rows": connection.execute(
                "SELECT COUNT(*) FROM normalized_skills WHERE source='boss_zhipin' "
                "AND prompt_version='stage_f2_real_v2' AND normalization_version='stage_f3_rules_v1'"
            ).fetchone()[0],
            "f3_jobs_with_skill_rows": connection.execute(
                "SELECT COUNT(DISTINCT job_id) FROM normalized_skills WHERE source='boss_zhipin' "
                "AND prompt_version='stage_f2_real_v2' AND normalization_version='stage_f3_rules_v1'"
            ).fetchone()[0],
            "f3_status_counts": {
                row["quality_status"]: row["count"]
                for row in connection.execute(
                    "SELECT quality_status, COUNT(*) AS count FROM normalized_skills "
                    "WHERE normalization_version='stage_f3_rules_v1' GROUP BY quality_status"
                )
            },
            "source_policy": dict(connection.execute(
                "SELECT name,license_status,collection_allowed,llm_processing_allowed,"
                "display_allowed,dataset_type FROM data_sources WHERE name='boss_zhipin'"
            ).fetchone()),
            "occupation_denominators": {
                row["occupation_category"]: row["count"]
                for row in connection.execute(
                    "SELECT j.occupation_category, COUNT(DISTINCT e.job_id) AS count "
                    "FROM job_extractions e JOIN jobs j ON j.source=e.source AND j.job_id=e.job_id "
                    "WHERE e.source='boss_zhipin' AND e.prompt_version='stage_f2_real_v2' "
                    "AND e.status='success' GROUP BY j.occupation_category"
                )
            },
        }
    if args.backup:
        summary["protected_tables_unchanged_from_backup"] = {
            table: _rows(args.database, table) == _rows(args.backup, table)
            for table in PROTECTED_TABLES
        }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

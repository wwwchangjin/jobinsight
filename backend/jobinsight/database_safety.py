from __future__ import annotations

import contextlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import Database


PRESERVED_TABLES = ("jobs", "raw_jobs", "data_sources", "collection_runs")
REQUIRED_SOURCE_COLUMNS = {
    "llm_processing_allowed",
    "display_allowed",
    "dataset_type",
}
REQUIRED_JOB_INDEXES = {
    "idx_jobs_dedupe_key",
    "idx_jobs_occupation",
    "idx_jobs_location",
    "idx_jobs_published",
}


class DatabasePreparationError(RuntimeError):
    """A database failed backup, migration rehearsal, or schema validation."""


def _read_only_connection(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{path.resolve().as_posix()}?mode=ro", uri=True
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def _counts(connection: sqlite3.Connection) -> dict[str, int]:
    return {
        table: int(connection.execute(f"SELECT COUNT(1) FROM {table}").fetchone()[0])
        for table in PRESERVED_TABLES
    }


def _job_snapshot(
    connection: sqlite3.Connection,
) -> tuple[list[str], list[tuple[Any, ...]]]:
    columns = [str(row["name"]) for row in connection.execute("PRAGMA table_info(jobs)")]
    quoted = ", ".join(f'"{column}"' for column in columns)
    rows = [
        tuple(row)
        for row in connection.execute(f"SELECT {quoted} FROM jobs ORDER BY id")
    ]
    return columns, rows


def _schema_checks(connection: sqlite3.Connection) -> dict[str, bool]:
    tables = {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    source_columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(data_sources)")
    }
    index_rows = connection.execute("PRAGMA index_list(jobs)").fetchall()
    indexes = {str(row["name"]) for row in index_rows}
    unique_source_job = False
    for row in index_rows:
        if not bool(row["unique"]):
            continue
        names = [
            str(item["name"])
            for item in connection.execute(f'PRAGMA index_info("{row["name"]}")')
        ]
        if names == ["source", "job_id"]:
            unique_source_job = True
            break
    integrity = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
    foreign_key_issues = connection.execute("PRAGMA foreign_key_check").fetchall()
    return {
        "job_extractions_created": "job_extractions" in tables,
        "source_policy_columns_added": REQUIRED_SOURCE_COLUMNS <= source_columns,
        "source_job_unique_constraint_present": unique_source_job,
        "required_job_indexes_present": REQUIRED_JOB_INDEXES <= indexes,
        "integrity_check_ok": integrity == "ok",
        "foreign_key_check_ok": not foreign_key_issues,
    }


def rehearse_schema_migration(source_path: str | Path) -> dict[str, Any]:
    import tempfile

    source = Path(source_path).resolve()
    before_stat = None
    report: dict[str, Any] = {
        "mode": "temporary_copy_migration_rehearsal",
        "source": str(source),
        "source_database_modified": False,
        "temporary_copy_cleaned": False,
        "success": False,
        "error_type": None,
        "error_message": None,
    }
    try:
        before_stat = (source.stat().st_size, source.stat().st_mtime_ns)
        with tempfile.TemporaryDirectory(prefix="jobinsight-migration-") as temporary:
            copy_path = Path(temporary) / "jobinsight-migration-copy.db"
            with contextlib.closing(_read_only_connection(source)) as source_connection:
                before_counts = _counts(source_connection)
                original_columns, before_jobs = _job_snapshot(source_connection)
                with contextlib.closing(sqlite3.connect(copy_path)) as destination:
                    source_connection.backup(destination)
                    destination.commit()

            Database(copy_path).initialize()
            with contextlib.closing(_read_only_connection(copy_path)) as migrated:
                after_counts = _counts(migrated)
                quoted = ", ".join(f'"{column}"' for column in original_columns)
                after_jobs = [
                    tuple(row)
                    for row in migrated.execute(
                        f"SELECT {quoted} FROM jobs ORDER BY id"
                    )
                ]
                checks = {
                    **_schema_checks(migrated),
                    "preserved_counts_equal": before_counts == after_counts,
                    "job_business_rows_unchanged": before_jobs == after_jobs,
                }
                integrity = str(
                    migrated.execute("PRAGMA integrity_check").fetchone()[0]
                )
                foreign_key_issue_count = len(
                    migrated.execute("PRAGMA foreign_key_check").fetchall()
                )
            report.update(
                {
                    "before_counts": before_counts,
                    "after_counts": after_counts,
                    "checks": checks,
                    "integrity_check": integrity,
                    "foreign_key_issue_count": foreign_key_issue_count,
                    "success": all(checks.values()),
                }
            )
        report["temporary_copy_cleaned"] = True
    except Exception as exc:
        report["error_type"] = exc.__class__.__name__
        report["error_message"] = " ".join(str(exc).split())[:1000]
    finally:
        if before_stat is not None and source.exists():
            after_stat = (source.stat().st_size, source.stat().st_mtime_ns)
            report["source_database_modified"] = before_stat != after_stat
            if report["source_database_modified"]:
                report["success"] = False
    return report


def create_sqlite_backup(
    source_path: str | Path,
    *,
    backup_directory: str | Path | None = None,
) -> Path:
    source = Path(source_path).resolve()
    directory = (
        Path(backup_directory).resolve()
        if backup_directory is not None
        else source.parent / "backups"
    )
    directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).astimezone().strftime("%Y%m%dT%H%M%S%f%z")
    destination = directory / f"{source.stem}-pre-import-{timestamp}.db"
    with contextlib.closing(_read_only_connection(source)) as original:
        with contextlib.closing(sqlite3.connect(destination)) as backup:
            original.backup(backup)
            backup.commit()
    with contextlib.closing(_read_only_connection(destination)) as verified:
        if verified.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            destination.unlink(missing_ok=True)
            raise DatabasePreparationError("SQLite backup failed integrity_check.")
    return destination


def prepare_database_for_import(
    database_path: str | Path,
    *,
    backup_directory: str | Path | None = None,
) -> dict[str, Any]:
    path = Path(database_path).resolve()
    existed = path.is_file() and path.stat().st_size > 0
    rehearsal: dict[str, Any] | None = None
    backup_path: Path | None = None
    if existed:
        rehearsal = rehearse_schema_migration(path)
        if not rehearsal.get("success"):
            raise DatabasePreparationError(
                "Database migration rehearsal failed; the source database was not changed."
            )
        backup_path = create_sqlite_backup(
            path, backup_directory=backup_directory
        )

    Database(path).initialize()
    with contextlib.closing(_read_only_connection(path)) as connection:
        checks = _schema_checks(connection)
    if not all(checks.values()):
        raise DatabasePreparationError(
            f"Database schema validation failed: {checks}"
        )
    return {
        "database": str(path),
        "database_existed": existed,
        "migration_rehearsal_success": (
            None if rehearsal is None else bool(rehearsal.get("success"))
        ),
        "backup_created": backup_path is not None,
        "backup_path": str(backup_path) if backup_path is not None else None,
        "schema_checks": checks,
    }


__all__ = [
    "DatabasePreparationError",
    "create_sqlite_backup",
    "prepare_database_for_import",
    "rehearse_schema_migration",
]

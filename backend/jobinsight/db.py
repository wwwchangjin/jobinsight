from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .cleaning import assess_quality
from .dedupe import content_fingerprint, job_dedupe_key
from .models import JobRecord, SourcePolicy, utc_now


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS data_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    base_url TEXT NOT NULL,
    terms_url TEXT,
    robots_url TEXT,
    license_status TEXT NOT NULL CHECK (
        license_status IN ('confirmed', 'authorized', 'pending', 'prohibited', 'unknown')
    ),
    license_name TEXT,
    license_url TEXT,
    requires_auth INTEGER NOT NULL DEFAULT 0 CHECK (requires_auth IN (0, 1)),
    collection_allowed INTEGER NOT NULL DEFAULT 0 CHECK (collection_allowed IN (0, 1)),
    llm_processing_allowed INTEGER NOT NULL DEFAULT 0 CHECK (llm_processing_allowed IN (0, 1)),
    display_allowed INTEGER NOT NULL DEFAULT 0 CHECK (display_allowed IN (0, 1)),
    dataset_type TEXT NOT NULL DEFAULT 'restricted',
    notes TEXT,
    checked_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_runs (
    id TEXT PRIMARY KEY,
    source_id INTEGER NOT NULL REFERENCES data_sources(id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    request_url TEXT,
    http_status INTEGER,
    pages_attempted INTEGER NOT NULL DEFAULT 0,
    items_fetched INTEGER NOT NULL DEFAULT 0,
    raw_inserted INTEGER NOT NULL DEFAULT 0,
    jobs_inserted INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS raw_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL REFERENCES data_sources(id),
    collection_run_id TEXT NOT NULL REFERENCES collection_runs(id),
    source_record_id TEXT NOT NULL,
    source_url TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    payload_format TEXT NOT NULL DEFAULT 'json',
    raw_payload TEXT NOT NULL,
    content_fingerprint TEXT NOT NULL,
    quality_status TEXT NOT NULL DEFAULT 'unprocessed',
    UNIQUE(source_id, content_fingerprint)
);

CREATE INDEX IF NOT EXISTS idx_raw_jobs_source_record
    ON raw_jobs(source_id, source_record_id);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL,
    company_name TEXT,
    job_title TEXT,
    industry TEXT,
    occupation_category TEXT,
    province TEXT,
    city TEXT,
    salary_raw TEXT,
    salary_min REAL CHECK (salary_min IS NULL OR salary_min >= 0),
    salary_max REAL CHECK (salary_max IS NULL OR salary_max >= 0),
    salary_period TEXT CHECK (
        salary_period IS NULL OR salary_period IN ('hour', 'day', 'month', 'year', 'other')
    ),
    salary_months INTEGER CHECK (salary_months IS NULL OR salary_months > 0),
    education TEXT,
    experience TEXT,
    employment_type TEXT,
    job_description TEXT,
    detail_status TEXT NOT NULL DEFAULT 'list_only' CHECK (
        detail_status IN ('full_jd', 'list_only')
    ),
    published_at TEXT,
    collected_at TEXT NOT NULL,
    quality_status TEXT NOT NULL CHECK (quality_status IN ('complete', 'partial', 'invalid')),
    missing_fields_json TEXT NOT NULL DEFAULT '[]',
    dedupe_key TEXT NOT NULL,
    raw_job_id INTEGER REFERENCES raw_jobs(id),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source, job_id)
);

CREATE INDEX IF NOT EXISTS idx_jobs_dedupe_key ON jobs(dedupe_key);
CREATE INDEX IF NOT EXISTS idx_jobs_occupation ON jobs(occupation_category);
CREATE INDEX IF NOT EXISTS idx_jobs_location ON jobs(province, city);
CREATE INDEX IF NOT EXISTS idx_jobs_published ON jobs(published_at);

CREATE TABLE IF NOT EXISTS job_extractions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_db_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    job_id TEXT NOT NULL,
    model_requested TEXT NOT NULL,
    model_response TEXT,
    prompt_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    input_quality TEXT NOT NULL,
    education TEXT,
    experience_years_min INTEGER CHECK (
        experience_years_min IS NULL OR experience_years_min >= 0
    ),
    professional_skills_json TEXT NOT NULL DEFAULT '[]',
    soft_skills_json TEXT NOT NULL DEFAULT '[]',
    certificates_json TEXT NOT NULL DEFAULT '[]',
    prompt_tokens INTEGER NOT NULL DEFAULT 0 CHECK (prompt_tokens >= 0),
    completion_tokens INTEGER NOT NULL DEFAULT 0 CHECK (completion_tokens >= 0),
    total_tokens INTEGER NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    error_type TEXT,
    error_message TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source, job_id, model_requested, prompt_version)
);

CREATE INDEX IF NOT EXISTS idx_job_extractions_job
    ON job_extractions(source, job_id);
CREATE INDEX IF NOT EXISTS idx_job_extractions_status
    ON job_extractions(status);

CREATE TABLE IF NOT EXISTS cleaned_job_descriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    job_id TEXT NOT NULL,
    cleaning_version TEXT NOT NULL,
    cleaning_status TEXT NOT NULL CHECK (cleaning_status IN ('clean', 'needs_review')),
    cleaned_jd TEXT NOT NULL,
    quality_flags_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source, job_id, cleaning_version),
    FOREIGN KEY(source, job_id) REFERENCES jobs(source, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_cleaned_jd_current
    ON cleaned_job_descriptions(source, job_id, cleaning_version);

CREATE TABLE IF NOT EXISTS normalized_education (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    job_id TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    education_raw TEXT,
    education_normalized TEXT NOT NULL CHECK (
        education_normalized IN ('学历不限', '大专', '本科', '硕士', '博士', '其他', '未标注')
    ),
    education_source TEXT NOT NULL CHECK (
        education_source IN ('f2_extraction', 'job_list', 'missing')
    ),
    normalization_reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source, job_id, normalization_version),
    FOREIGN KEY(source, job_id) REFERENCES jobs(source, job_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_normalized_education_current
    ON normalized_education(source, normalization_version, education_normalized);

CREATE TABLE IF NOT EXISTS normalized_skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_db_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    extraction_id INTEGER NOT NULL REFERENCES job_extractions(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    job_id TEXT NOT NULL,
    model_requested TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    normalization_version TEXT NOT NULL,
    original_skill TEXT NOT NULL,
    normalized_skill TEXT NOT NULL,
    original_skill_type TEXT NOT NULL CHECK (original_skill_type IN ('professional', 'soft')),
    skill_type TEXT NOT NULL CHECK (skill_type IN ('professional', 'soft')),
    skill_category TEXT NOT NULL,
    quality_status TEXT NOT NULL CHECK (quality_status IN ('accepted', 'needs_review', 'filtered')),
    normalization_reason TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(extraction_id, normalization_version, original_skill_type, original_skill)
);

CREATE INDEX IF NOT EXISTS idx_normalized_skills_current
    ON normalized_skills(source, prompt_version, normalization_version, quality_status);
CREATE INDEX IF NOT EXISTS idx_normalized_skills_job
    ON normalized_skills(source, job_id, normalization_version);
CREATE INDEX IF NOT EXISTS idx_normalized_skills_name
    ON normalized_skills(normalized_skill, skill_category, skill_type);
"""


class JobClassificationConflictError(ValueError):
    """A stable source/job_id was assigned two different standard occupations."""


def _is_empty_update_value(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class _ClosingConnection(sqlite3.Connection):
    """Commit/rollback like sqlite3.Connection and also release Windows handles."""

    def __exit__(self, exc_type, exc_value, traceback):
        result = super().__exit__(exc_type, exc_value, traceback)
        self.close()
        return result


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, factory=_ClosingConnection, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA_SQL)
            columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(jobs)")
            }
            if "detail_status" not in columns:
                connection.execute(
                    "ALTER TABLE jobs ADD COLUMN detail_status TEXT NOT NULL "
                    "DEFAULT 'list_only' CHECK (detail_status IN ('full_jd', 'list_only'))"
                )
                connection.execute(
                    "UPDATE jobs SET detail_status = 'full_jd' "
                    "WHERE job_description IS NOT NULL AND TRIM(job_description) <> ''"
                )
            source_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(data_sources)")
            }
            source_migrations = {
                "llm_processing_allowed": (
                    "ALTER TABLE data_sources ADD COLUMN llm_processing_allowed "
                    "INTEGER NOT NULL DEFAULT 0 CHECK (llm_processing_allowed IN (0, 1))"
                ),
                "display_allowed": (
                    "ALTER TABLE data_sources ADD COLUMN display_allowed "
                    "INTEGER NOT NULL DEFAULT 0 CHECK (display_allowed IN (0, 1))"
                ),
                "dataset_type": (
                    "ALTER TABLE data_sources ADD COLUMN dataset_type "
                    "TEXT NOT NULL DEFAULT 'restricted'"
                ),
            }
            for column, statement in source_migrations.items():
                if column not in source_columns:
                    connection.execute(statement)

    def register_source(self, policy: SourcePolicy) -> int:
        now = utc_now()
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO data_sources (
                    name, kind, base_url, terms_url, robots_url, license_status,
                    license_name, license_url, requires_auth, collection_allowed,
                    llm_processing_allowed, display_allowed, dataset_type,
                    notes, checked_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    kind=excluded.kind, base_url=excluded.base_url,
                    terms_url=excluded.terms_url, robots_url=excluded.robots_url,
                    license_status=excluded.license_status,
                    license_name=excluded.license_name, license_url=excluded.license_url,
                    requires_auth=excluded.requires_auth,
                    collection_allowed=excluded.collection_allowed,
                    llm_processing_allowed=excluded.llm_processing_allowed,
                    display_allowed=excluded.display_allowed,
                    dataset_type=excluded.dataset_type,
                    notes=excluded.notes, checked_at=excluded.checked_at,
                    updated_at=excluded.updated_at
                """,
                (
                    policy.name, policy.kind, policy.base_url, policy.terms_url,
                    policy.robots_url, policy.license_status, policy.license_name,
                    policy.license_url, int(policy.requires_auth),
                    int(policy.collection_allowed), int(policy.llm_processing_allowed),
                    int(policy.display_allowed), policy.dataset_type,
                    policy.notes, policy.checked_at,
                    now, now,
                ),
            )
            row = connection.execute(
                "SELECT id FROM data_sources WHERE name = ?", (policy.name,)
            ).fetchone()
            assert row is not None
            return int(row["id"])

    def start_run(self, source_id: int) -> str:
        run_id = str(uuid.uuid4())
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO collection_runs (id, source_id, started_at, status) "
                "VALUES (?, ?, ?, 'running')",
                (run_id, source_id, utc_now()),
            )
        return run_id

    def finish_run(self, run_id: str, *, status: str, **stats: Any) -> None:
        allowed = {
            "request_url", "http_status", "pages_attempted", "items_fetched",
            "raw_inserted", "jobs_inserted", "duplicates", "error_message",
        }
        unknown = set(stats) - allowed
        if unknown:
            raise ValueError(f"Unknown run statistics: {sorted(unknown)}")
        values = {"finished_at": utc_now(), "status": status, **stats}
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self.connect() as connection:
            connection.execute(
                f"UPDATE collection_runs SET {assignments} WHERE id = ?",
                (*values.values(), run_id),
            )

    def save_raw_job(
        self,
        *,
        source_id: int,
        run_id: str,
        source_record_id: str,
        source_url: str,
        payload: dict[str, Any],
        quality_status: str = "unprocessed",
    ) -> tuple[int, bool]:
        fingerprint = content_fingerprint(payload)
        raw_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO raw_jobs (
                    source_id, collection_run_id, source_record_id, source_url,
                    fetched_at, raw_payload, content_fingerprint, quality_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id, run_id, source_record_id, source_url, utc_now(),
                    raw_json, fingerprint, quality_status,
                ),
            )
            inserted = cursor.rowcount == 1
            row = connection.execute(
                "SELECT id FROM raw_jobs WHERE source_id = ? AND content_fingerprint = ?",
                (source_id, fingerprint),
            ).fetchone()
            assert row is not None
            return int(row["id"]), inserted

    def upsert_job(self, record: JobRecord, raw_job_id: int) -> bool:
        values = record.as_dict()
        values["missing_fields_json"] = json.dumps(
            values.pop("missing_fields"), ensure_ascii=False
        )
        values["raw_job_id"] = raw_job_id
        now = utc_now()
        values["created_at"] = now
        values["updated_at"] = now
        columns = list(values)
        placeholders = ", ".join("?" for _ in columns)
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT * FROM jobs WHERE source = ? AND job_id = ?",
                (record.source, record.job_id),
            ).fetchone()
            if existing is None:
                connection.execute(
                    f"INSERT INTO jobs ({', '.join(columns)}) VALUES ({placeholders})",
                    tuple(values[column] for column in columns),
                )
                return True

            existing_category = str(existing["occupation_category"] or "").strip()
            incoming_category = str(values.get("occupation_category") or "").strip()
            if (
                existing_category
                and incoming_category
                and existing_category != incoming_category
            ):
                raise JobClassificationConflictError(
                    f"Classification conflict for {record.source}/{record.job_id}: "
                    f"existing={existing_category!r}, incoming={incoming_category!r}."
                )

            merged = dict(existing)
            protected_fields = {
                "source_url",
                "company_name",
                "job_title",
                "industry",
                "occupation_category",
                "province",
                "city",
                "salary_raw",
                "salary_min",
                "salary_max",
                "salary_period",
                "salary_months",
                "education",
                "experience",
                "employment_type",
                "published_at",
            }
            for column in protected_fields:
                incoming = values.get(column)
                if not _is_empty_update_value(incoming):
                    merged[column] = incoming

            incoming_description = values.get("job_description")
            incoming_full = (
                values.get("detail_status") == "full_jd"
                and not _is_empty_update_value(incoming_description)
            )
            existing_description = existing["job_description"]
            if incoming_full:
                merged["job_description"] = incoming_description
                merged["detail_status"] = "full_jd"
            elif not _is_empty_update_value(existing_description):
                merged["job_description"] = existing_description
                merged["detail_status"] = "full_jd"
            else:
                merged["job_description"] = None
                merged["detail_status"] = "list_only"

            if not _is_empty_update_value(values.get("collected_at")):
                merged["collected_at"] = values["collected_at"]
            merged["raw_job_id"] = raw_job_id
            merged["updated_at"] = now
            merged["dedupe_key"] = job_dedupe_key(
                merged.get("company_name"),
                merged.get("job_title"),
                merged.get("province"),
                merged.get("city"),
                merged.get("job_description"),
            )
            quality_status, missing = assess_quality(merged)
            merged["quality_status"] = quality_status
            merged["missing_fields_json"] = json.dumps(missing, ensure_ascii=False)

            update_columns = [
                column
                for column in columns
                if column not in {"source", "job_id", "created_at"}
            ]
            assignments = ", ".join(f"{column} = ?" for column in update_columns)
            connection.execute(
                f"UPDATE jobs SET {assignments} WHERE source = ? AND job_id = ?",
                (
                    *(merged[column] for column in update_columns),
                    record.source,
                    record.job_id,
                ),
            )
            return False

    def counts(self) -> dict[str, int]:
        with self.connect() as connection:
            return {
                table: int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                for table in ("data_sources", "collection_runs", "raw_jobs", "jobs")
            }


__all__ = [
    "Database",
    "JobClassificationConflictError",
    "SCHEMA_SQL",
]


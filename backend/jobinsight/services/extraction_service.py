from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from jobinsight.db import Database
from jobinsight.llm.job_extractor import JobExtractor
from jobinsight.models import utc_now


class LLMProcessingPolicyError(PermissionError):
    """Raised before reading JD text when source policy blocks third-party LLM use."""


@dataclass(slots=True)
class ExtractionRunSummary:
    source: str
    model_requested: str
    prompt_version: str
    eligible: int = 0
    skipped_success: int = 0
    succeeded: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _source_policy(database: Database, source: str) -> Any:
    with database.connect() as connection:
        row = connection.execute(
            "SELECT * FROM data_sources WHERE name = ?", (source,)
        ).fetchone()
    if row is None:
        raise LLMProcessingPolicyError(f"Source {source!r} is not registered.")
    if not bool(row["llm_processing_allowed"]):
        raise LLMProcessingPolicyError(
            f"Source {source!r} is not authorized for third-party LLM processing."
        )
    return row


def _start_attempt(
    database: Database,
    *,
    job_db_id: int,
    source: str,
    job_id: str,
    model_requested: str,
    prompt_version: str,
    input_quality: str,
) -> None:
    now = utc_now()
    with database.connect() as connection:
        connection.execute(
            """
            INSERT INTO job_extractions (
                job_db_id, source, job_id, model_requested, prompt_version,
                status, input_quality, started_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?, ?, ?)
            ON CONFLICT(source, job_id, model_requested, prompt_version) DO UPDATE SET
                job_db_id=excluded.job_db_id,
                status='running', input_quality=excluded.input_quality,
                model_response=NULL, education=NULL, experience_years_min=NULL,
                professional_skills_json='[]', soft_skills_json='[]',
                certificates_json='[]', prompt_tokens=0, completion_tokens=0,
                total_tokens=0, error_type=NULL, error_message=NULL,
                started_at=excluded.started_at, finished_at=NULL,
                updated_at=excluded.updated_at
            """,
            (
                job_db_id,
                source,
                job_id,
                model_requested,
                prompt_version,
                input_quality,
                now,
                now,
                now,
            ),
        )


def _finish_success(
    database: Database,
    *,
    source: str,
    job_id: str,
    model_requested: str,
    prompt_version: str,
    result: Any,
) -> None:
    now = utc_now()
    with database.connect() as connection:
        connection.execute(
            """
            UPDATE job_extractions SET
                status='success', model_response=?, education=?,
                experience_years_min=?, professional_skills_json=?,
                soft_skills_json=?, certificates_json=?, prompt_tokens=?,
                completion_tokens=?, total_tokens=?, finished_at=?, updated_at=?
            WHERE source=? AND job_id=? AND model_requested=? AND prompt_version=?
            """,
            (
                result.model,
                result.education,
                result.experience_years_min,
                json.dumps(result.professional_skills, ensure_ascii=False),
                json.dumps(result.soft_skills, ensure_ascii=False),
                json.dumps(result.certificates, ensure_ascii=False),
                result.usage.prompt_tokens,
                result.usage.completion_tokens,
                result.usage.total_tokens,
                now,
                now,
                source,
                job_id,
                model_requested,
                prompt_version,
            ),
        )


def _finish_failure(
    database: Database,
    *,
    source: str,
    job_id: str,
    model_requested: str,
    prompt_version: str,
    error: Exception,
) -> None:
    now = utc_now()
    message = " ".join(str(error).split())[:1000]
    with database.connect() as connection:
        connection.execute(
            """
            UPDATE job_extractions SET
                status='failed', error_type=?, error_message=?,
                finished_at=?, updated_at=?
            WHERE source=? AND job_id=? AND model_requested=? AND prompt_version=?
            """,
            (
                error.__class__.__name__,
                message,
                now,
                now,
                source,
                job_id,
                model_requested,
                prompt_version,
            ),
        )


def run_pending_extractions(
    database: Database,
    extractor: JobExtractor,
    *,
    source: str,
    model_requested: str,
    prompt_version: str = "job_extractor_v1",
    limit: int | None = None,
    retry_failed: bool = True,
) -> ExtractionRunSummary:
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive.")
    database.initialize()
    _source_policy(database, source)  # Gate before selecting or reading any JD text.
    summary = ExtractionRunSummary(source, model_requested, prompt_version)
    with database.connect() as connection:
        candidates = connection.execute(
            """
            SELECT j.id, j.job_id, j.job_title, j.job_description, j.detail_status,
                   e.status AS extraction_status
            FROM jobs AS j
            LEFT JOIN job_extractions AS e
              ON e.source=j.source AND e.job_id=j.job_id
             AND e.model_requested=? AND e.prompt_version=?
            WHERE j.source=? AND j.detail_status='full_jd'
              AND j.job_description IS NOT NULL AND TRIM(j.job_description) <> ''
            ORDER BY j.id
            """,
            (model_requested, prompt_version, source),
        ).fetchall()

    runnable = []
    for row in candidates:
        if row["extraction_status"] == "success":
            summary.skipped_success += 1
            continue
        if row["extraction_status"] == "failed" and not retry_failed:
            continue
        runnable.append(row)
    if limit is not None:
        runnable = runnable[:limit]
    summary.eligible = len(runnable)

    for row in runnable:
        _start_attempt(
            database,
            job_db_id=int(row["id"]),
            source=source,
            job_id=str(row["job_id"]),
            model_requested=model_requested,
            prompt_version=prompt_version,
            input_quality=str(row["detail_status"]),
        )
        try:
            result = extractor.extract(
                job_id=str(row["job_id"]),
                job_title=str(row["job_title"] or ""),
                job_description=str(row["job_description"] or ""),
                input_quality=str(row["detail_status"]),
            )
        except Exception as exc:  # Per-record isolation is part of the service contract.
            summary.failed += 1
            _finish_failure(
                database,
                source=source,
                job_id=str(row["job_id"]),
                model_requested=model_requested,
                prompt_version=prompt_version,
                error=exc,
            )
            continue
        summary.succeeded += 1
        summary.prompt_tokens += result.usage.prompt_tokens
        summary.completion_tokens += result.usage.completion_tokens
        summary.total_tokens += result.usage.total_tokens
        _finish_success(
            database,
            source=source,
            job_id=str(row["job_id"]),
            model_requested=model_requested,
            prompt_version=prompt_version,
            result=result,
        )
    return summary


__all__ = [
    "ExtractionRunSummary",
    "LLMProcessingPolicyError",
    "run_pending_extractions",
]

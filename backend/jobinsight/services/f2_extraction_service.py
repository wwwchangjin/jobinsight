from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from jobinsight.db import Database
from jobinsight.llm.job_extractor import JobExtractor
from jobinsight.services.extraction_service import (
    LLMProcessingPolicyError,
    _finish_failure,
    _finish_success,
    _source_policy,
    _start_attempt,
)


PILOT_OCCUPATIONS = (
    "软件开发",
    "金融财会",
    "市场营销",
    "人力资源",
    "教育",
    "制造工程",
    "物流供应链",
    "设计新媒体",
)


class CleanedJDInputError(ValueError):
    """Raised when the F1 JSONL cannot safely drive F2 extraction."""


@dataclass(frozen=True, slots=True)
class CleanedExtractionCandidate:
    job_db_id: int
    source: str
    job_id: str
    occupation_category: str
    job_title: str
    cleaned_jd: str
    input_quality: str
    cleaning_version: str
    previous_status: str | None = None


@dataclass(frozen=True, slots=True)
class PilotPlanItem:
    occupation_category: str
    clean_count: int
    job_id: str
    previous_status: str | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class CleanedExtractionPlan:
    source: str
    input_file: str
    database: str
    model_requested: str
    prompt_version: str
    mode: str
    total_clean_records: int
    items: tuple[PilotPlanItem, ...]

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["items"] = [item.as_dict() for item in self.items]
        return payload


@dataclass(slots=True)
class CleanedExtractionRunSummary:
    source: str
    input_file: str
    database: str
    model_requested: str
    prompt_version: str
    mode: str
    selected: int = 0
    skipped_success: int = 0
    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    elapsed_seconds: float = 0.0
    records: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_jsonl(path: Path, *, source: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise CleanedJDInputError(f"Cleaned JD input does not exist: {path}")
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CleanedJDInputError(
                f"Invalid JSON on cleaned JD line {line_number}."
            ) from exc
        if not isinstance(payload, dict):
            raise CleanedJDInputError(
                f"Cleaned JD line {line_number} must be a JSON object."
            )
        record_source = str(payload.get("source") or "").strip()
        job_id = str(payload.get("job_id") or "").strip()
        status = str(payload.get("cleaning_status") or "").strip()
        if record_source != source:
            raise CleanedJDInputError(
                f"Cleaned JD line {line_number} has unexpected source {record_source!r}."
            )
        if not job_id:
            raise CleanedJDInputError(f"Cleaned JD line {line_number} has no job_id.")
        key = (record_source, job_id)
        if key in seen:
            raise CleanedJDInputError(
                f"Duplicate source + job_id in cleaned input: {record_source}/{job_id}."
            )
        seen.add(key)
        if status != "clean":
            continue
        if "cleaned_jd" not in payload or not str(payload["cleaned_jd"] or "").strip():
            raise CleanedJDInputError(
                f"Clean record {record_source}/{job_id} has no cleaned_jd; raw JD fallback is forbidden."
            )
        records.append(payload)
    if not records:
        raise CleanedJDInputError("No clean JD records are available in the F1 input.")
    return records


def _database_rows(
    database: Path,
    *,
    source: str,
    model_requested: str,
    prompt_version: str,
) -> tuple[dict[str, sqlite3.Row], dict[str, Any]]:
    connection = sqlite3.connect(
        f"file:{database.resolve().as_posix()}?mode=ro", uri=True
    )
    connection.row_factory = sqlite3.Row
    try:
        policy = connection.execute(
            "SELECT license_status, collection_allowed, llm_processing_allowed, "
            "display_allowed, dataset_type FROM data_sources WHERE name=?",
            (source,),
        ).fetchone()
        if policy is None:
            raise LLMProcessingPolicyError(f"Source {source!r} is not registered.")
        if not bool(policy["llm_processing_allowed"]):
            raise LLMProcessingPolicyError(
                f"Source {source!r} is not authorized for third-party LLM processing."
            )
        rows = connection.execute(
            """
            SELECT j.id, j.job_id, j.job_title, j.occupation_category,
                   j.detail_status, e.status AS extraction_status
            FROM jobs AS j
            LEFT JOIN job_extractions AS e
              ON e.source=j.source AND e.job_id=j.job_id
             AND e.model_requested=? AND e.prompt_version=?
            WHERE j.source=? AND j.detail_status='full_jd'
            ORDER BY j.occupation_category, j.job_id
            """,
            (model_requested, prompt_version, source),
        ).fetchall()
        return {str(row["job_id"]): row for row in rows}, dict(policy)
    finally:
        connection.close()


def _load_candidates(
    input_path: str | Path,
    database_path: str | Path,
    *,
    source: str,
    model_requested: str,
    prompt_version: str,
) -> list[CleanedExtractionCandidate]:
    path = Path(input_path).resolve()
    database = Path(database_path).resolve()
    inputs = _read_jsonl(path, source=source)
    database_rows, _policy = _database_rows(
        database,
        source=source,
        model_requested=model_requested,
        prompt_version=prompt_version,
    )
    candidates: list[CleanedExtractionCandidate] = []
    for payload in inputs:
        job_id = str(payload["job_id"]).strip()
        row = database_rows.get(job_id)
        if row is None:
            raise CleanedJDInputError(
                f"Cleaned input {source}/{job_id} is not a full_jd database job."
            )
        category = str(row["occupation_category"] or "").strip()
        if category != str(payload.get("occupation_category") or "").strip():
            raise CleanedJDInputError(
                f"Occupation mismatch for {source}/{job_id}; extraction is blocked."
            )
        candidates.append(
            CleanedExtractionCandidate(
                job_db_id=int(row["id"]),
                source=source,
                job_id=job_id,
                occupation_category=category,
                job_title=str(row["job_title"] or "").strip(),
                cleaned_jd=str(payload["cleaned_jd"]).strip(),
                input_quality=str(payload["cleaning_status"]),
                cleaning_version=str(payload.get("cleaning_version") or "unknown"),
                previous_status=(
                    str(row["extraction_status"])
                    if row["extraction_status"] is not None
                    else None
                ),
            )
        )
    return sorted(candidates, key=lambda item: (item.occupation_category, item.job_id))


def _select_candidates(
    candidates: Iterable[CleanedExtractionCandidate], *, mode: str
) -> tuple[list[CleanedExtractionCandidate], dict[str, int]]:
    candidate_list = list(candidates)
    counts: dict[str, int] = {}
    by_category: dict[str, list[CleanedExtractionCandidate]] = {}
    for candidate in candidate_list:
        counts[candidate.occupation_category] = counts.get(candidate.occupation_category, 0) + 1
        by_category.setdefault(candidate.occupation_category, []).append(candidate)
    if mode == "all_clean":
        return candidate_list, counts
    if mode != "pilot":
        raise ValueError("mode must be 'pilot' or 'all_clean'.")
    missing = [category for category in PILOT_OCCUPATIONS if not by_category.get(category)]
    if missing:
        raise CleanedJDInputError(
            f"Pilot requires one clean full_jd for every occupation; missing={missing}."
        )
    selected = [
        sorted(by_category[category], key=lambda item: item.job_id)[0]
        for category in PILOT_OCCUPATIONS
    ]
    return selected, counts


def build_cleaned_extraction_plan(
    input_path: str | Path,
    database_path: str | Path,
    *,
    source: str,
    model_requested: str,
    prompt_version: str,
    mode: str = "pilot",
) -> CleanedExtractionPlan:
    candidates = _load_candidates(
        input_path,
        database_path,
        source=source,
        model_requested=model_requested,
        prompt_version=prompt_version,
    )
    selected, counts = _select_candidates(candidates, mode=mode)
    return CleanedExtractionPlan(
        source=source,
        input_file=str(Path(input_path).resolve()),
        database=str(Path(database_path).resolve()),
        model_requested=model_requested,
        prompt_version=prompt_version,
        mode=mode,
        total_clean_records=len(candidates),
        items=tuple(
            PilotPlanItem(
                occupation_category=item.occupation_category,
                clean_count=counts[item.occupation_category],
                job_id=item.job_id,
                previous_status=item.previous_status,
            )
            for item in selected
        ),
    )


def run_cleaned_extractions(
    input_path: str | Path,
    database_path: str | Path,
    extractor: JobExtractor,
    *,
    source: str,
    model_requested: str,
    prompt_version: str,
    mode: str = "pilot",
    retry_failed: bool = True,
    clock: Callable[[], float] = time.perf_counter,
) -> CleanedExtractionRunSummary:
    database = Database(database_path)
    _source_policy(database, source)
    candidates = _load_candidates(
        input_path,
        database_path,
        source=source,
        model_requested=model_requested,
        prompt_version=prompt_version,
    )
    selected, _counts = _select_candidates(candidates, mode=mode)
    summary = CleanedExtractionRunSummary(
        source=source,
        input_file=str(Path(input_path).resolve()),
        database=str(Path(database_path).resolve()),
        model_requested=model_requested,
        prompt_version=prompt_version,
        mode=mode,
        selected=len(selected),
    )
    run_started = clock()
    for item in selected:
        if item.previous_status == "success":
            summary.skipped_success += 1
            summary.records.append(
                {
                    "occupation_category": item.occupation_category,
                    "job_id": item.job_id,
                    "status": "skipped_success",
                    "elapsed_seconds": 0.0,
                }
            )
            continue
        if item.previous_status == "failed" and not retry_failed:
            summary.records.append(
                {
                    "occupation_category": item.occupation_category,
                    "job_id": item.job_id,
                    "status": "skipped_failed",
                    "elapsed_seconds": 0.0,
                }
            )
            continue
        _start_attempt(
            database,
            job_db_id=item.job_db_id,
            source=source,
            job_id=item.job_id,
            model_requested=model_requested,
            prompt_version=prompt_version,
            input_quality=f"{item.input_quality}:{item.cleaning_version}",
        )
        summary.attempted += 1
        started = clock()
        try:
            result = extractor.extract(
                job_id=item.job_id,
                job_title=item.job_title,
                job_description=item.cleaned_jd,
                input_quality=f"{item.input_quality}:{item.cleaning_version}",
            )
        except Exception as exc:  # Per-record isolation is required for the batch.
            elapsed = max(clock() - started, 0.0)
            summary.failed += 1
            _finish_failure(
                database,
                source=source,
                job_id=item.job_id,
                model_requested=model_requested,
                prompt_version=prompt_version,
                error=exc,
            )
            summary.records.append(
                {
                    "occupation_category": item.occupation_category,
                    "job_id": item.job_id,
                    "status": "failed",
                    "error_type": exc.__class__.__name__,
                    "error_message": " ".join(str(exc).split())[:500],
                    "elapsed_seconds": round(elapsed, 3),
                }
            )
            continue
        elapsed = max(clock() - started, 0.0)
        summary.succeeded += 1
        summary.prompt_tokens += result.usage.prompt_tokens
        summary.completion_tokens += result.usage.completion_tokens
        summary.total_tokens += result.usage.total_tokens
        _finish_success(
            database,
            source=source,
            job_id=item.job_id,
            model_requested=model_requested,
            prompt_version=prompt_version,
            result=result,
        )
        summary.records.append(
            {
                "occupation_category": item.occupation_category,
                "job_id": item.job_id,
                "status": "success",
                "model_response": result.model,
                "prompt_tokens": result.usage.prompt_tokens,
                "completion_tokens": result.usage.completion_tokens,
                "total_tokens": result.usage.total_tokens,
                "education": result.education,
                "experience_years_min": result.experience_years_min,
                "professional_skills": result.professional_skills,
                "soft_skills": result.soft_skills,
                "certificates": result.certificates,
                "elapsed_seconds": round(elapsed, 3),
            }
        )
    summary.elapsed_seconds = round(max(clock() - run_started, 0.0), 3)
    return summary


__all__ = [
    "CleanedExtractionPlan",
    "CleanedExtractionRunSummary",
    "CleanedJDInputError",
    "PILOT_OCCUPATIONS",
    "build_cleaned_extraction_plan",
    "run_cleaned_extractions",
]

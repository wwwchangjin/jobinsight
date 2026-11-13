from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .collectors.base import Collector
from .db import Database


@dataclass(slots=True)
class RunSummary:
    run_id: str
    source: str
    status: str
    pages_attempted: int = 0
    items_fetched: int = 0
    raw_inserted: int = 0
    jobs_inserted: int = 0
    duplicates: int = 0
    error_message: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _write_json(path: str | Path, payload: Any) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(destination)


def run_collection(
    collector: Collector,
    database: Database,
    *,
    max_pages: int | None = None,
    raw_output: str | Path | None = None,
    processed_output: str | Path | None = None,
) -> RunSummary:
    collector.check_license()  # Must happen before a run or any network/file read.
    database.initialize()
    source_id = database.register_source(collector.policy)
    run_id = database.start_run(source_id)
    summary = RunSummary(run_id=run_id, source=collector.policy.name, status="running")
    raw_pages: list[dict[str, Any]] = []
    normalized_records: list[dict[str, Any]] = []
    request_url: str | None = None
    http_status: int | None = None

    try:
        for page in collector.pages(max_pages=max_pages):
            summary.pages_attempted += 1
            summary.items_fetched += len(page.records)
            request_url = page.request_url
            http_status = page.http_status
            raw_pages.append(page.raw_response)
            for raw_record in page.records:
                source_record_id = collector.source_record_id(raw_record)
                raw_id, raw_created = database.save_raw_job(
                    source_id=source_id,
                    run_id=run_id,
                    source_record_id=source_record_id,
                    source_url=page.request_url,
                    payload=raw_record,
                )
                summary.raw_inserted += int(raw_created)
                normalized = collector.normalize(raw_record)
                inserted = database.upsert_job(normalized, raw_id)
                summary.jobs_inserted += int(inserted)
                summary.duplicates += int(not inserted)
                normalized_records.append(normalized.as_dict())

        if raw_output is not None:
            _write_json(
                raw_output,
                {"source": collector.policy.name, "run_id": run_id, "pages": raw_pages},
            )
        if processed_output is not None:
            _write_json(
                processed_output,
                {"source": collector.policy.name, "run_id": run_id, "jobs": normalized_records},
            )
        summary.status = "success"
        database.finish_run(
            run_id,
            status="success",
            request_url=request_url,
            http_status=http_status,
            pages_attempted=summary.pages_attempted,
            items_fetched=summary.items_fetched,
            raw_inserted=summary.raw_inserted,
            jobs_inserted=summary.jobs_inserted,
            duplicates=summary.duplicates,
        )
        return summary
    except Exception as exc:
        summary.status = "failed"
        summary.error_message = str(exc)
        database.finish_run(
            run_id,
            status="failed",
            request_url=request_url,
            http_status=http_status,
            pages_attempted=summary.pages_attempted,
            items_fetched=summary.items_fetched,
            raw_inserted=summary.raw_inserted,
            jobs_inserted=summary.jobs_inserted,
            duplicates=summary.duplicates,
            error_message=str(exc),
        )
        raise


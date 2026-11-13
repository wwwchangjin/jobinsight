from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from jobinsight.cleaning import assess_quality, clean_text, parse_salary
from jobinsight.collectors.base import CollectionPage, Collector, CollectorError
from jobinsight.dedupe import job_dedupe_key
from jobinsight.models import JobRecord, SourcePolicy, utc_now


class AuthorizedFileCollector(Collector):
    """CSV/JSON input with mandatory provenance and license metadata."""

    def __init__(
        self,
        path: str | Path,
        *,
        source_name: str,
        source_url: str,
        license_name: str,
        license_url: str,
        license_status: str = "confirmed",
    ) -> None:
        self.path = Path(path)
        if not all(clean_text(value) for value in (source_name, source_url, license_name, license_url)):
            raise ValueError("Source name/URL and license name/URL are required.")
        self.policy = SourcePolicy(
            name=source_name,
            kind="authorized_file_import",
            base_url=source_url,
            license_status=license_status,
            collection_allowed=True,
            license_name=license_name,
            license_url=license_url,
            requires_auth=False,
            notes=f"Imported from {self.path.name}",
        )

    def _read_records(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            raise CollectorError(f"Import file does not exist: {self.path}")
        suffix = self.path.suffix.lower()
        if suffix == ".csv":
            with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
                return [dict(row) for row in csv.DictReader(handle)]
        if suffix == ".json":
            with self.path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if isinstance(payload, dict):
                payload = payload.get("jobs") or payload.get("data")
            if not isinstance(payload, list) or not all(isinstance(row, dict) for row in payload):
                raise CollectorError("JSON import must be a list or contain a jobs/data list.")
            return payload
        raise CollectorError("Only .csv and .json imports are supported.")

    def request_page(self, page_number: int) -> CollectionPage:
        if page_number != 1:
            raise CollectorError("File imports contain one logical page.")
        records = self._read_records()
        return CollectionPage(
            page_number=1,
            request_url=self.policy.base_url,
            http_status=0,
            raw_response={"import_file": str(self.path), "record_count": len(records)},
            records=records,
            has_next=False,
        )

    def source_record_id(self, raw_record: dict[str, Any]) -> str:
        record_id = clean_text(raw_record.get("job_id"))
        if record_id is None:
            raise CollectorError("Imported records require a job_id.")
        return record_id

    def normalize(self, raw_record: dict[str, Any]) -> JobRecord:
        salary = parse_salary(raw_record.get("salary_raw"))

        def number(name: str, fallback: float | None) -> float | None:
            text = clean_text(raw_record.get(name))
            if text is None:
                return fallback
            try:
                return float(text)
            except ValueError as exc:
                raise CollectorError(f"{name} must be numeric or empty: {text}") from exc

        def integer(name: str, fallback: int | None) -> int | None:
            text = clean_text(raw_record.get(name))
            if text is None:
                return fallback
            try:
                return int(text)
            except ValueError as exc:
                raise CollectorError(f"{name} must be an integer or empty: {text}") from exc

        source_url = clean_text(raw_record.get("source_url")) or self.policy.base_url
        fields: dict[str, Any] = {
            "job_id": self.source_record_id(raw_record),
            "source": self.policy.name,
            "source_url": source_url,
            "company_name": clean_text(raw_record.get("company_name")),
            "job_title": clean_text(raw_record.get("job_title")),
            "industry": clean_text(raw_record.get("industry")),
            "occupation_category": clean_text(raw_record.get("occupation_category")),
            "province": clean_text(raw_record.get("province")),
            "city": clean_text(raw_record.get("city")),
            "salary_raw": salary.raw,
            "salary_min": number("salary_min", salary.minimum),
            "salary_max": number("salary_max", salary.maximum),
            "salary_period": clean_text(raw_record.get("salary_period")) or salary.period,
            "salary_months": integer("salary_months", salary.months),
            "education": clean_text(raw_record.get("education")),
            "experience": clean_text(raw_record.get("experience")),
            "employment_type": clean_text(raw_record.get("employment_type")),
            "job_description": clean_text(raw_record.get("job_description")),
            "published_at": clean_text(raw_record.get("published_at")),
            "collected_at": clean_text(raw_record.get("collected_at")) or utc_now(),
        }
        quality_status, missing = assess_quality(fields)
        dedupe_key = job_dedupe_key(
            fields["company_name"], fields["job_title"], fields["province"],
            fields["city"], fields["job_description"]
        )
        return JobRecord(
            **fields,
            quality_status=quality_status,
            missing_fields=missing,
            dedupe_key=dedupe_key,
        )


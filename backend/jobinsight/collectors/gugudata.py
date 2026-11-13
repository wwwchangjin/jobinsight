from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from jobinsight.cleaning import assess_quality, clean_text
from jobinsight.collectors.base import CollectionPage, Collector, CollectorError
from jobinsight.dedupe import job_dedupe_key
from jobinsight.http import HTTPClient
from jobinsight.models import JobRecord, SourcePolicy


DEMO_URL = "https://api.gugudata.com/employment/recruitment-positions/demo"


def _iso_datetime(value: object) -> str | None:
    text = clean_text(value)
    if text is None:
        return None
    # GuGuData uses millisecond timestamps without an explicit zone. Preserve the
    # published wall-clock value instead of inventing a timezone.
    try:
        return datetime.fromisoformat(text).isoformat(timespec="milliseconds")
    except ValueError:
        return text


class GuGuDataDemoCollector(Collector):
    """Official fixed development sample; never calls the paid endpoint."""

    policy = SourcePolicy(
        name="gugudata_recruitment_demo",
        kind="api_demo",
        base_url=DEMO_URL,
        license_status="confirmed",
        collection_allowed=True,
        license_name="Official development/demo scope",
        license_url="https://www.gugudata.com/api/details/recruitmentpositions",
        terms_url="https://www.gugudata.com/license",
        requires_auth=False,
        notes=(
            "Fixed 10-record demo for interface testing and development. "
            "Formal pagination requires paid authorization."
        ),
        checked_at="2026-11-12T00:00:00+08:00",
    )

    def __init__(self, client: HTTPClient | None = None) -> None:
        self.client = client or HTTPClient()

    def request_page(self, page_number: int) -> CollectionPage:
        if page_number != 1:
            raise CollectorError("The official demo is fixed and does not support pagination.")
        response = self.client.get_json(DEMO_URL)
        if not isinstance(response.payload, dict):
            raise CollectorError("GuGuData demo response is not a JSON object.")
        status = response.payload.get("DataStatus") or {}
        if status.get("StatusCode") != 100:
            raise CollectorError(
                f"GuGuData business error: {status.get('StatusDescription', 'unknown')}"
            )
        records = response.payload.get("Data")
        if not isinstance(records, list):
            raise CollectorError("GuGuData response Data is not a list.")
        return CollectionPage(
            page_number=1,
            request_url=response.url,
            http_status=response.status,
            raw_response=response.payload,
            records=[record for record in records if isinstance(record, dict)],
            has_next=False,
        )

    def source_record_id(self, raw_record: dict[str, Any]) -> str:
        record_id = clean_text(raw_record.get("PositionId"))
        if record_id is None:
            raise CollectorError("GuGuData record is missing PositionId.")
        return record_id

    def normalize(self, raw_record: dict[str, Any]) -> JobRecord:
        job_id = self.source_record_id(raw_record)
        fields: dict[str, Any] = {
            "job_id": job_id,
            "source": self.policy.name,
            "source_url": DEMO_URL,
            "company_name": clean_text(raw_record.get("OrganizationName")),
            "job_title": clean_text(raw_record.get("PositionName")),
            "industry": None,
            "occupation_category": clean_text(raw_record.get("PositionCategory")),
            "province": clean_text(raw_record.get("Province")),
            "city": clean_text(raw_record.get("City")),
            "salary_raw": None,
            "salary_min": None,
            "salary_max": None,
            "salary_period": None,
            "salary_months": None,
            "education": clean_text(raw_record.get("EducationRequirement")),
            "experience": clean_text(raw_record.get("ExperienceRequirement")),
            "employment_type": None,
            "job_description": clean_text(raw_record.get("PositionDescription")),
            "published_at": _iso_datetime(raw_record.get("PublishedAt")),
            "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        quality_status, missing = assess_quality(fields)
        dedupe_key = job_dedupe_key(
            fields["company_name"],
            fields["job_title"],
            fields["province"],
            fields["city"],
            fields["job_description"],
        )
        return JobRecord(
            **fields,
            quality_status=quality_status,
            missing_fields=missing,
            dedupe_key=dedupe_key,
        )


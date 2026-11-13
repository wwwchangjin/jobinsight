from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(slots=True)
class JobRecord:
    job_id: str
    source: str
    source_url: str
    company_name: str | None
    job_title: str | None
    industry: str | None = None
    occupation_category: str | None = None
    province: str | None = None
    city: str | None = None
    salary_raw: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: str | None = None
    salary_months: int | None = None
    education: str | None = None
    experience: str | None = None
    employment_type: str | None = None
    job_description: str | None = None
    detail_status: str = ""
    published_at: str | None = None
    collected_at: str = field(default_factory=utc_now)
    quality_status: str = "partial"
    missing_fields: list[str] = field(default_factory=list)
    dedupe_key: str = ""

    def __post_init__(self) -> None:
        if not self.detail_status:
            self.detail_status = "full_jd" if self.job_description else "list_only"
        if self.detail_status not in {"full_jd", "list_only"}:
            raise ValueError(f"Unsupported detail_status: {self.detail_status}")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SourcePolicy:
    name: str
    kind: str
    base_url: str
    license_status: str
    collection_allowed: bool
    license_name: str | None = None
    license_url: str | None = None
    terms_url: str | None = None
    robots_url: str | None = None
    requires_auth: bool = False
    notes: str | None = None
    checked_at: str | None = None
    llm_processing_allowed: bool = False
    display_allowed: bool = False
    dataset_type: str = "restricted"


@dataclass(frozen=True, slots=True)
class HTTPResult:
    status: int
    url: str
    payload: Any
    raw_text: str


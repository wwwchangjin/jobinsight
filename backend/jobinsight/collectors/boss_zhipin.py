from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from jobinsight.cleaning import assess_quality, clean_text, parse_salary
from jobinsight.collectors.base import CollectionPage, Collector, CollectorError
from jobinsight.dedupe import job_dedupe_key
from jobinsight.models import JobRecord, SourcePolicy, utc_now


SYNTHETIC_POLICY = SourcePolicy(
    name="boss_zhipin_synthetic",
    kind="offline_synthetic_fixture",
    base_url="https://example.invalid/jobinsight/boss-synthetic",
    license_status="confirmed",
    collection_allowed=True,
    license_name="JobInsight synthetic test data",
    license_url="https://example.invalid/jobinsight/synthetic-license",
    requires_auth=False,
    notes="Generated fixture only; contains no platform job text.",
    llm_processing_allowed=True,
    display_allowed=True,
    dataset_type="synthetic_demo",
)


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CollectorError(f"BOSS JSON file cannot be read: {path}") from exc
    except json.JSONDecodeError as exc:
        raise CollectorError(f"BOSS JSON file is invalid: {path}") from exc


def _records(payload: Any, keys: tuple[str, ...], label: str) -> list[dict[str, Any]]:
    value = payload
    if isinstance(payload, dict):
        value = next((payload[key] for key in keys if key in payload), None)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise CollectorError(f"{label} JSON must be a list or contain a {keys!r} list.")
    return value


def _split_tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [text for item in value if (text := clean_text(item))]
    text = clean_text(value)
    return [] if text is None else [part.strip() for part in re.split(r"\s*\|\s*", text) if part.strip()]


def _sanitized_source_url(value: Any, fallback: str) -> str:
    url = clean_text(value) or fallback
    try:
        parts = urlsplit(url)
        filtered = [
            (key, item)
            for key, item in parse_qsl(parts.query, keep_blank_values=True)
            if key.casefold() not in {"securityid", "security_id", "lid"}
        ]
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(filtered), parts.fragment)
        )
    except ValueError:
        return fallback


class BossZhipinJSONCollector(Collector):
    """Offline adapter for the embedded scraper's list and detail JSON outputs."""

    def __init__(
        self,
        list_path: str | Path,
        detail_path: str | Path | None = None,
        *,
        policy: SourcePolicy = SYNTHETIC_POLICY,
        occupation_category: str | None = None,
        search_keyword: str | None = None,
    ) -> None:
        self.list_path = Path(list_path)
        self.detail_path = Path(detail_path) if detail_path is not None else None
        self.policy = policy
        self.occupation_category = clean_text(occupation_category)
        self.search_keyword = clean_text(search_keyword)

    def check_license(self) -> None:
        """Offline JSON adaptation is controlled separately from acquisition.

        SourcePolicy is still registered verbatim so LLM and display restrictions
        remain enforceable. Reading an operator-provided local JSON file is not a
        new network collection action.
        """

        return None

    def _joined_records(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        list_payload = _load_json(self.list_path)
        jobs = _records(list_payload, ("jobs",), "BOSS list")
        metadata = {
            key: list_payload.get(key)
            for key in ("keyword", "city", "scraped_at", "filters", "filter_desc")
            if isinstance(list_payload, dict) and key in list_payload
        }
        if self.search_keyword is not None:
            metadata["keyword"] = self.search_keyword
        if self.occupation_category is not None:
            metadata["occupation_category"] = self.occupation_category

        details: list[dict[str, Any]] = []
        if self.detail_path is not None:
            details = _records(_load_json(self.detail_path), ("details", "jobs"), "BOSS detail")

        detail_by_id: dict[str, dict[str, Any]] = {}
        for detail in details:
            job_id = clean_text(detail.get("job_id"))
            if job_id is None:
                raise CollectorError("Every BOSS detail record requires job_id.")
            if job_id in detail_by_id:
                raise CollectorError(f"Duplicate BOSS detail job_id: {job_id}")
            detail_by_id[job_id] = detail

        joined: list[dict[str, Any]] = []
        list_ids: set[str] = set()
        for job in jobs:
            job_id = clean_text(job.get("job_id"))
            if job_id is None:
                raise CollectorError("Every BOSS list record requires job_id.")
            if job_id in list_ids:
                raise CollectorError(f"Duplicate BOSS list job_id: {job_id}")
            list_ids.add(job_id)
            joined.append({"job_id": job_id, "list": job, "detail": detail_by_id.get(job_id), "metadata": metadata})

        orphan_ids = sorted(set(detail_by_id) - list_ids)
        if orphan_ids:
            raise CollectorError(f"BOSS details have no matching list job_id: {orphan_ids}")
        return joined, metadata

    def request_page(self, page_number: int) -> CollectionPage:
        if page_number != 1:
            raise CollectorError("BOSS JSON adaptation contains one logical page.")
        records, metadata = self._joined_records()
        return CollectionPage(
            page_number=1,
            request_url=str(self.list_path),
            http_status=0,
            raw_response={
                "adapter": "boss-zhipin-scraper-v2.4.0-json",
                "list_file": str(self.list_path),
                "detail_file": str(self.detail_path) if self.detail_path else None,
                "metadata": metadata,
                "record_count": len(records),
            },
            records=records,
            has_next=False,
        )

    def source_record_id(self, raw_record: dict[str, Any]) -> str:
        job_id = clean_text(raw_record.get("job_id"))
        if job_id is None:
            raise CollectorError("Joined BOSS record requires job_id.")
        return job_id

    def normalize(self, raw_record: dict[str, Any]) -> JobRecord:
        listed = raw_record.get("list") or {}
        detail = raw_record.get("detail") or {}
        metadata = raw_record.get("metadata") or {}
        tags = _split_tags(detail.get("tags_list") or listed.get("tags"))
        education = next(
            (tag for tag in tags if tag in {"学历不限", "初中及以下", "高中", "中专/中技", "大专", "本科", "硕士", "博士"}),
            None,
        )
        experience = next(
            (tag for tag in tags if any(token in tag for token in ("经验", "年", "应届", "在校"))),
            None,
        )
        location = clean_text(detail.get("location")) or clean_text(listed.get("location"))
        location_parts = [part.strip() for part in (location or "").split("·") if part.strip()]
        city = clean_text(metadata.get("city")) or (location_parts[0] if location_parts else None)
        salary = parse_salary(detail.get("salary") or listed.get("salary"))
        salary_period = salary.period
        if salary_period is None and salary.raw and re.search(
            r"\d+(?:\.\d+)?\s*(?:-|~|至|到)\s*\d+(?:\.\d+)?\s*[Kk]",
            salary.raw,
        ):
            # BOSS list/detail JSON expresses monthly salary bands as `10-15K`
            # and may omit the otherwise explicit `/月` suffix.
            salary_period = "month"
        description = clean_text(detail.get("jd"))
        source_url = _sanitized_source_url(
            clean_text(detail.get("job_link"))
            or clean_text(detail.get("link"))
            or clean_text(listed.get("job_link"))
            or self.policy.base_url,
            self.policy.base_url,
        )
        fields: dict[str, Any] = {
            "job_id": self.source_record_id(raw_record),
            "source": self.policy.name,
            "source_url": source_url,
            "company_name": (
                clean_text(detail.get("company"))
                or clean_text(listed.get("company"))
                or clean_text(listed.get("company_name"))
                or clean_text(listed.get("brand_name"))
                # Embedded scraper v2.4.0 stores the API's brandName in the
                # legacy boss_name output field. boss_title/encrypt_boss_id
                # are recruiter fields and are deliberately not used here.
                or clean_text(listed.get("boss_name"))
            ),
            "job_title": clean_text(detail.get("title")) or clean_text(listed.get("title")),
            "industry": clean_text(listed.get("company_industry")),
            "occupation_category": (
                self.occupation_category
                or clean_text(listed.get("occupation_category"))
            ),
            "province": None,
            "city": city,
            "salary_raw": salary.raw,
            "salary_min": salary.minimum,
            "salary_max": salary.maximum,
            "salary_period": salary_period,
            "salary_months": salary.months,
            "education": education,
            "experience": experience,
            "employment_type": None,
            "job_description": description,
            "detail_status": "full_jd" if description else "list_only",
            "published_at": None,
            "collected_at": clean_text(metadata.get("scraped_at")) or utc_now(),
        }
        quality_status, missing = assess_quality(fields)
        return JobRecord(
            **fields,
            quality_status=quality_status,
            missing_fields=missing,
            dedupe_key=job_dedupe_key(
                fields["company_name"], fields["job_title"], fields["province"],
                fields["city"], fields["job_description"],
            ),
        )


__all__ = ["BossZhipinJSONCollector", "SYNTHETIC_POLICY"]

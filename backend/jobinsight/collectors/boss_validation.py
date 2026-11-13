from __future__ import annotations

import json
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any


class BossPreflightError(ValueError):
    """BOSS JSON failed a structural or safety preflight check."""


PII_PATTERNS = {
    "mainland_mobile": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "email": re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I),
    "id_card": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "wechat_or_qq_label": re.compile(r"微信|vx|wechat|QQ", re.I),
}
NOISE_MARKERS = {
    "login_or_expand": ("登录后查看", "登录查看完整内容", "展开全文", "登录/注册"),
    "platform_safety": ("BOSS直聘安全提示", "违规招聘", "求职安全"),
    "page_sections": ("工商信息", "公司介绍", "相关推荐", "相似职位", "职位推荐"),
}
SENSITIVE_KEYS = frozenset(
    {
        "security_id",
        "securityId",
        "lid",
        "encrypt_boss_id",
        "encryptBossId",
        "boss_title",
        "boss_active_status",
    }
)


def _load(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise BossPreflightError(f"{label} JSON cannot be read: {path}") from exc
    except json.JSONDecodeError as exc:
        raise BossPreflightError(f"{label} JSON is invalid: {path}") from exc


def _records(payload: Any, keys: tuple[str, ...], label: str) -> list[dict[str, Any]]:
    value = payload
    if isinstance(payload, dict):
        value = next((payload[key] for key in keys if key in payload), None)
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise BossPreflightError(
            f"{label} JSON must be an array or contain one of {keys!r}."
        )
    return value


def _present(value: Any) -> bool:
    return value is not None and (not isinstance(value, str) or bool(value.strip()))


def _tags(row: dict[str, Any]) -> list[str]:
    value = row.get("tags")
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in re.split(r"\s*\|\s*", str(value or "")) if part.strip()]


def _quartile(values: list[int], index: int) -> float | int | None:
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return statistics.quantiles(values, n=4, method="inclusive")[index]


def validate_boss_json(
    list_path: str | Path,
    detail_path: str | Path | None = None,
    *,
    expected_keyword: str | None = None,
    expected_city: str | None = None,
    occupation_category: str | None = None,
    planned_detail_count: int | None = None,
    require_occupation: bool = True,
) -> dict[str, Any]:
    list_source = Path(list_path)
    detail_source = Path(detail_path) if detail_path is not None else None
    list_payload = _load(list_source, "BOSS list")
    jobs = _records(list_payload, ("jobs",), "BOSS list")
    detail_payload: Any = [] if detail_source is None else _load(detail_source, "BOSS detail")
    details = _records(detail_payload, ("details", "jobs"), "BOSS detail")
    metadata = list_payload if isinstance(list_payload, dict) else {}

    errors: list[str] = []
    actual_keyword = str(metadata.get("keyword") or "").strip()
    actual_city = str(metadata.get("city") or "").strip()
    if expected_keyword and actual_keyword != expected_keyword.strip():
        errors.append(
            f"List keyword does not match manifest: expected {expected_keyword!r}."
        )
    if expected_city and actual_city != expected_city.strip():
        errors.append(f"List city does not match manifest: expected {expected_city!r}.")
    if require_occupation and not str(occupation_category or "").strip():
        errors.append("A standard occupation_category is required before import.")

    list_ids = [str(row.get("job_id") or "").strip() for row in jobs]
    detail_ids = [str(row.get("job_id") or "").strip() for row in details]
    empty_list_ids = sum(not value for value in list_ids)
    empty_detail_ids = sum(not value for value in detail_ids)
    duplicate_list_ids = len([value for value in list_ids if value]) - len(
        {value for value in list_ids if value}
    )
    duplicate_detail_ids = len([value for value in detail_ids if value]) - len(
        {value for value in detail_ids if value}
    )
    orphan_ids = sorted(
        {value for value in detail_ids if value} - {value for value in list_ids if value}
    )
    if empty_list_ids:
        errors.append(f"{empty_list_ids} list records have empty job_id.")
    if empty_detail_ids:
        errors.append(f"{empty_detail_ids} detail records have empty job_id.")
    if duplicate_list_ids:
        errors.append(f"{duplicate_list_ids} duplicate list job_id values were found.")
    if duplicate_detail_ids:
        errors.append(f"{duplicate_detail_ids} duplicate detail job_id values were found.")
    if orphan_ids:
        errors.append(f"{len(orphan_ids)} detail job_id values have no matching list record.")

    detail_by_id = {
        str(row.get("job_id") or "").strip(): row
        for row in details
        if str(row.get("job_id") or "").strip()
    }
    jd_values = [
        str(row.get("jd") or "").strip()
        for row in details
        if str(row.get("jd") or "").strip()
    ]
    jd_lengths = sorted(map(len, jd_values))
    suspected_truncation = sum(
        len(value) < 120
        or value.endswith(("...", "…", "登录后查看", "登录查看完整内容", "展开全文"))
        for value in jd_values
    )
    noise_counts = {
        name: sum(any(marker in value for marker in markers) for value in jd_values)
        for name, markers in NOISE_MARKERS.items()
    }

    sensitive_counts: Counter[str] = Counter()
    for row in [*jobs, *details]:
        for key in SENSITIVE_KEYS:
            if _present(row.get(key)):
                sensitive_counts[key] += 1
    contact_counts = {
        name: sum(bool(pattern.search(value)) for value in jd_values)
        for name, pattern in PII_PATTERNS.items()
    }

    requested = planned_detail_count if planned_detail_count is not None else 0
    if requested < 0:
        raise BossPreflightError("planned_detail_count cannot be negative.")
    planned_ids = [value for value in list_ids[:requested] if value]
    returned_ids = sorted(value for value in detail_by_id)
    missing_planned = [value for value in planned_ids if value not in detail_by_id]
    education_count = 0
    experience_count = 0
    for row in jobs:
        tags = _tags(row)
        education_count += int(
            any(tag in {"学历不限", "大专", "本科", "硕士", "博士"} for tag in tags)
        )
        experience_count += int(
            any(any(token in tag for token in ("经验", "年", "应届", "在校")) for tag in tags)
        )

    matched_full_jd = sum(
        bool(str(detail_by_id.get(job_id, {}).get("jd") or "").strip())
        for job_id in list_ids
        if job_id
    )
    report = {
        "mode": "offline_preflight",
        "database_written": False,
        "valid": not errors,
        "errors": errors,
        "task": {
            "keyword": actual_keyword or None,
            "city": actual_city or None,
            "occupation_category": occupation_category,
        },
        "list": {
            "record_count": len(jobs),
            "job_id_nonempty": len(jobs) - empty_list_ids,
            "duplicate_job_ids": duplicate_list_ids,
            "job_link_nonempty": sum(_present(row.get("job_link")) for row in jobs),
            "title_nonempty": sum(_present(row.get("title")) for row in jobs),
            "company_nonempty": sum(
                any(
                    _present(row.get(key))
                    for key in (
                        "company",
                        "company_name",
                        "brand_name",
                        "boss_name",
                    )
                )
                for row in jobs
            ),
            "company_field_counts": {
                key: sum(_present(row.get(key)) for row in jobs)
                for key in (
                    "company",
                    "company_name",
                    "brand_name",
                    "boss_name",
                )
            },
            "city_nonempty": sum(
                bool(actual_city or str(row.get("location") or "").strip()) for row in jobs
            ),
            "salary_nonempty": sum(_present(row.get("salary")) for row in jobs),
            "education_nonempty": education_count,
            "experience_nonempty": experience_count,
        },
        "details": {
            "record_count": len(details),
            "job_id_nonempty": len(details) - empty_detail_ids,
            "duplicate_job_ids": duplicate_detail_ids,
            "orphan_detail_count": len(orphan_ids),
            "company_nonempty": sum(
                any(
                    _present(row.get(key))
                    for key in ("company", "company_name", "brand_name")
                )
                for row in details
            ),
            "full_jd": matched_full_jd,
            "list_only": max(len(jobs) - matched_full_jd, 0),
            "jd_length": {
                "count": len(jd_lengths),
                "minimum": min(jd_lengths) if jd_lengths else None,
                "p25": _quartile(jd_lengths, 0),
                "median": statistics.median(jd_lengths) if jd_lengths else None,
                "p75": _quartile(jd_lengths, 2),
                "maximum": max(jd_lengths) if jd_lengths else None,
                "mean": round(statistics.mean(jd_lengths), 1) if jd_lengths else None,
            },
            "suspected_truncation": suspected_truncation,
            "noise_marker_records": noise_counts,
        },
        "sensitive": {
            "context_key_counts": dict(sorted(sensitive_counts.items())),
            "contact_pattern_records": contact_counts,
            "values_redacted": True,
        },
        "detail_audit": {
            "planned_detail_job_ids": planned_ids,
            "returned_detail_job_ids": returned_ids,
            "missing_planned_detail_job_ids": missing_planned,
            "successful_detail_count": len(jd_values),
            "attempted_count": None,
            "attempted_count_status": "unknown_upstream_does_not_record_attempts",
            "unknown_attempt_count": len(missing_planned),
        },
    }
    return report


def require_valid_preflight(report: dict[str, Any]) -> None:
    errors = report.get("errors")
    if errors:
        raise BossPreflightError("BOSS JSON preflight failed: " + "; ".join(errors))


__all__ = [
    "BossPreflightError",
    "validate_boss_json",
    "require_valid_preflight",
]

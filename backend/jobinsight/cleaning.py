from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


MISSING_MARKERS = frozenset({"", "-", "--", "null", "none", "n/a", "暂无", "未知"})
NEGOTIABLE_MARKERS = ("面议", "薪资面议", "待遇面议")


def clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", str(value))
    text = re.sub(r"\s+", " ", text).strip()
    return None if text.lower() in MISSING_MARKERS else text


@dataclass(frozen=True, slots=True)
class SalaryResult:
    raw: str | None
    minimum: float | None
    maximum: float | None
    period: str | None
    months: int | None


_NUMBER = r"(\d+(?:\.\d+)?)"
_UNIT = r"(万|千|k|K|元)?"
_RANGE = re.compile(_NUMBER + _UNIT + r"\s*(?:-|~|至|—|–)\s*" + _NUMBER + _UNIT)
_SINGLE = re.compile(_NUMBER + _UNIT)


def _multiplier(unit: str | None) -> float:
    if unit == "万":
        return 10_000.0
    if unit in {"千", "k", "K"}:
        return 1_000.0
    return 1.0


def parse_salary(value: object) -> SalaryResult:
    raw = clean_text(value)
    if raw is None:
        return SalaryResult(None, None, None, None, None)
    if any(marker in raw for marker in NEGOTIABLE_MARKERS):
        return SalaryResult(raw, None, None, None, None)

    compact = raw.replace(",", "").replace("，", "")
    lower = compact.lower()
    period = None
    if any(token in lower for token in ("/月", "每月", "月薪", "·月", "／月")):
        period = "month"
    elif any(token in lower for token in ("/年", "每年", "年薪", "／年")):
        period = "year"
    elif any(token in lower for token in ("/天", "每天", "日薪", "/日", "／天")):
        period = "day"
    elif any(token in lower for token in ("/时", "/小时", "每小时", "时薪")):
        period = "hour"

    months_match = re.search(r"(?:·|\*)\s*(1[0-9]|[1-9])\s*薪", compact)
    months = int(months_match.group(1)) if months_match else None

    match = _RANGE.search(compact)
    if match:
        low_number, low_unit, high_number, high_unit = match.groups()
        # If only one endpoint carries a unit, that unit applies to the range.
        low_unit = low_unit or high_unit
        high_unit = high_unit or low_unit
        minimum = float(low_number) * _multiplier(low_unit)
        maximum = float(high_number) * _multiplier(high_unit)
        if minimum > maximum:
            minimum, maximum = maximum, minimum
        return SalaryResult(raw, minimum, maximum, period, months)

    match = _SINGLE.search(compact)
    if match and period:
        number, unit = match.groups()
        amount = float(number) * _multiplier(unit)
        return SalaryResult(raw, amount, amount, period, months)

    # Keep unrecognized salary text as raw data; do not invent a numeric value.
    return SalaryResult(raw, None, None, period, months)


def assess_quality(record: dict[str, object]) -> tuple[str, list[str]]:
    identity_fields = ("job_id", "source_url", "company_name", "job_title", "job_description")
    analysis_fields = (
        "occupation_category", "province", "city", "salary_raw", "education", "experience"
    )
    missing_identity = [
        name for name in identity_fields if clean_text(record.get(name)) is None
    ]
    missing_analysis = [
        name for name in analysis_fields if clean_text(record.get(name)) is None
    ]
    missing = missing_identity + missing_analysis
    if len(missing_identity) >= 3:
        return "invalid", missing
    if missing:
        return "partial", missing
    return "complete", missing


from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


EDUCATION_NORMALIZATION_VERSION = "stage_g2_1_education_v1"
EDUCATION_CATEGORIES = ("学历不限", "大专", "本科", "硕士", "博士", "其他", "未标注")


@dataclass(frozen=True, slots=True)
class EducationNormalizationResult:
    education_raw: str | None
    education_normalized: str
    normalization_reason: str


def _clean(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip().casefold()
    text = text.replace("’", "'").replace("‘", "'")
    return re.sub(r"[\s\u3000,，。;；:：/、()（）\[\]【】]+", " ", text).strip()


_UNLIMITED = (
    r"学历\s*(?:不|无)限",
    r"不限\s*学历",
    r"无\s*学历\s*要求",
    r"学历\s*不作\s*要求",
    r"education\s+(?:is\s+)?not\s+required",
    r"no\s+(?:minimum\s+)?(?:education|degree)\s+requirement",
)

_LEVEL_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("大专", (r"大专", r"专科", r"高职", r"associate(?:'s)?\s+degree")),
    ("本科", (r"本科", r"学士", r"bachelor(?:'s)?(?:\s+degree)?", r"undergraduate\s+degree")),
    ("硕士", (r"硕士", r"master(?:'s)?(?:\s+degree)?", r"postgraduate\s+degree")),
    ("博士", (r"博士", r"doctoral(?:\s+degree)?", r"doctorate", r"ph\.?\s*d\.?")),
)


def normalize_education(value: str | None) -> EducationNormalizationResult:
    raw = None if value is None else str(value).strip()
    if not raw:
        return EducationNormalizationResult(raw, "未标注", "empty_or_missing")
    text = _clean(raw)
    if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in _UNLIMITED):
        return EducationNormalizationResult(raw, "学历不限", "explicitly_unrestricted")

    # The categories are ordered from the lowest supported threshold upward.
    # For a reliable compound condition such as 本科/硕士 or 本科及以上,
    # the first matched level is therefore the explicit minimum threshold.
    for category, patterns in _LEVEL_PATTERNS:
        if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns):
            return EducationNormalizationResult(raw, category, f"explicit_{category}_minimum")

    return EducationNormalizationResult(raw, "其他", "education_related_but_level_uncertain")


__all__ = [
    "EDUCATION_CATEGORIES",
    "EDUCATION_NORMALIZATION_VERSION",
    "EducationNormalizationResult",
    "normalize_education",
]

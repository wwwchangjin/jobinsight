from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jobinsight.config import PROJECT_ROOT


@dataclass(frozen=True, slots=True)
class SkillNormalizationResult:
    original_skill: str
    normalized_skill: str
    original_skill_type: str
    skill_type: str
    skill_category: str
    quality_status: str
    normalization_reason: str


def _key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


class SkillNormalizer:
    def __init__(self, config_path: str | Path | None = None) -> None:
        path = Path(config_path) if config_path else PROJECT_ROOT / "config" / "skill_normalization.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.version = str(payload["normalization_version"])
        self.aliases = {_key(k): str(v) for k, v in payload["aliases"].items()}
        self.ambiguous = {_key(v) for v in payload["ambiguous_exact"]}
        self.broad = {_key(v) for v in payload["broad_exact"]}
        self.personality = {_key(v) for v in payload["personality_only"]}
        self.noise = tuple(_key(v) for v in payload["noise_contains"])
        self.duty_prefixes = tuple(_key(v) for v in payload["duty_prefixes"])
        self.category_skills = {
            category: {_key(skill) for skill in skills}
            for category, skills in payload["category_skills"].items()
        }
        self.category_keywords = {
            category: tuple(_key(value) for value in values)
            for category, values in payload["category_keywords"].items()
        }

    def normalize(self, value: str, original_type: str) -> SkillNormalizationResult:
        original = unicodedata.normalize("NFKC", str(value)).strip()
        original = re.sub(r"\s+", " ", original)
        key = _key(original)
        normalized = self.aliases.get(key, original)
        normalized_key = _key(normalized)
        reason: list[str] = []
        if normalized != original:
            reason.append("alias_or_name_normalized")
        elif key != original.casefold():
            reason.append("unicode_or_whitespace_normalized")
        else:
            reason.append("kept_original")

        status = "accepted"
        category = "其他待分类"
        if not original:
            status, reason = "filtered", ["empty_skill"]
        elif key in self.personality:
            status, reason = "filtered", ["personality_or_attitude_not_skill"]
        elif any(token in key for token in self.noise):
            status, reason = "filtered", ["benefit_or_duty_noise"]
        elif any(key.startswith(prefix) for prefix in self.duty_prefixes):
            status, reason = "filtered", ["whole_duty_phrase"]
        elif key in self.ambiguous:
            status, reason = "needs_review", ["ambiguous_context_do_not_merge"]
        elif key in self.broad:
            status, reason = "needs_review", ["overly_broad_without_context"]

        for candidate, values in self.category_skills.items():
            if normalized_key in values:
                category = candidate
                break
        if category == "其他待分类":
            for candidate, keywords in self.category_keywords.items():
                if any(keyword in normalized_key for keyword in keywords):
                    category = candidate
                    break
        if original_type == "soft" and category == "其他待分类":
            category = "软技能"
        if category == "软技能":
            skill_type = "soft"
        else:
            skill_type = "professional"
        if category == "其他待分类" and status == "accepted":
            status = "needs_review"
            reason.append("unclassified_skill")
        if original_type != skill_type:
            reason.append(f"reclassified_from_{original_type}")
        return SkillNormalizationResult(
            original_skill=original,
            normalized_skill=normalized,
            original_skill_type=original_type,
            skill_type=skill_type,
            skill_category=category,
            quality_status=status,
            normalization_reason=";".join(reason),
        )


__all__ = ["SkillNormalizer", "SkillNormalizationResult"]

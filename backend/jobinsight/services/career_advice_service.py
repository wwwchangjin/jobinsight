from __future__ import annotations

import json
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from jobinsight.db import Database
from jobinsight.skill_keys import canonical, folded
from .data_service import LATEST_EXTRACTION_JOIN


SMALL_SAMPLE_WARNING = "当前样本量较少，分析结果仅用于功能演示。"
SMALL_SAMPLE_THRESHOLD = 10

class OccupationNotFoundError(LookupError):
    """The occupation has no jobs in sources permitted for display."""


class NoValidExtractionError(LookupError):
    """The occupation exists but has no successful structured extraction."""


def normalize_skill(value: str) -> str:
    return canonical(value)


def clean_user_skills(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = unicodedata.normalize("NFKC", str(value)).strip()
        if not cleaned:
            continue
        key = normalize_skill(cleaned)
        if key and key not in seen:
            result.append(cleaned)
            seen.add(key)
    return result


@dataclass(frozen=True, slots=True)
class SkillStatistic:
    skill: str
    category: str
    job_count: int
    sample_size: int
    matched: bool


def classify_career_skill(skill_type: str, skill_category: str | None) -> str:
    """Map the F3 taxonomy to the three stable career-page groups."""
    if skill_category == "其他待分类":
        return "other"
    return "soft" if skill_type == "soft" else "professional"


@dataclass(frozen=True, slots=True)
class CareerAnalysis:
    occupation: str
    dataset_type: str
    sources: list[str]
    sample_size: int
    user_skills: list[str]
    matched_skills: list[str]
    unmatched_required_skills: list[str]
    skill_statistics: list[SkillStatistic]
    education_requirements: list[str]
    experience_years_min_values: list[int]
    certificate_requirements: list[str]
    sample_warning: str | None
    is_demo: bool
    ai_processing_allowed: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _loads_list(value: Any) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item.strip() for item in parsed if isinstance(item, str) and item.strip()]


class CareerAdviceService:
    """Deterministic, non-persistent career skill-gap analysis."""

    def __init__(self, database: Database) -> None:
        self.database = database
        self.database.initialize()

    def analyze(self, occupation: str, user_skills: Iterable[str]) -> CareerAnalysis:
        selected_occupation = unicodedata.normalize("NFKC", str(occupation)).strip()
        cleaned_user_skills = clean_user_skills(user_skills)
        if not selected_occupation:
            raise ValueError("occupation is required.")
        if not cleaned_user_skills:
            raise ValueError("At least one non-empty user skill is required.")

        with self.database.connect() as connection:
            displayable_jobs = int(
                connection.execute(
                    """
                    SELECT COUNT(*)
                    FROM jobs AS j
                    JOIN data_sources AS ds ON ds.name=j.source
                    WHERE ds.display_allowed=1 AND j.occupation_category=?
                    """,
                    (selected_occupation,),
                ).fetchone()[0]
            )
            if displayable_jobs == 0:
                raise OccupationNotFoundError(
                    f"Occupation {selected_occupation!r} has no displayable job data."
                )
            rows = connection.execute(
                """
                SELECT j.source, j.job_id, ds.dataset_type,
                       ds.llm_processing_allowed, e.education,
                       e.experience_years_min, e.professional_skills_json,
                       e.soft_skills_json, e.certificates_json, e.prompt_version
                FROM jobs AS j
                JOIN data_sources AS ds ON ds.name=j.source
                JOIN job_extractions AS e ON e.id = (
                    SELECT e2.id
                    FROM job_extractions AS e2
                    WHERE e2.source=j.source AND e2.job_id=j.job_id
                      AND e2.status='success'
                    ORDER BY CASE WHEN e2.prompt_version='stage_f2_real_v2' THEN 0 ELSE 1 END,
                             e2.updated_at DESC, e2.id DESC
                    LIMIT 1
                )
                WHERE ds.display_allowed=1 AND j.occupation_category=?
                ORDER BY j.source, j.job_id
                """,
                (selected_occupation,),
            ).fetchall()
            normalized_rows = connection.execute(
                f"""
                SELECT ns.source, ns.job_id, ns.normalized_skill, ns.skill_type,
                       ns.skill_category, ns.quality_status, ns.original_skill, c.cleaned_jd,
                       e.professional_skills_json, e.soft_skills_json
                FROM normalized_skills AS ns
                JOIN jobs AS j ON j.source=ns.source AND j.job_id=ns.job_id AND ns.job_db_id=j.id
                JOIN data_sources AS ds ON ds.name=ns.source
                {LATEST_EXTRACTION_JOIN}
                JOIN cleaned_job_descriptions AS c ON c.id=(
                    SELECT id FROM cleaned_job_descriptions WHERE source=j.source AND job_id=j.job_id
                    ORDER BY updated_at DESC, id DESC LIMIT 1
                ) AND c.cleaning_status='clean'
                WHERE ds.display_allowed=1 AND j.occupation_category=? AND j.detail_status='full_jd'
                  AND ns.extraction_id=e.id AND ns.prompt_version=e.prompt_version AND e.job_db_id=j.id
                  AND ns.normalization_version='stage_f3_rules_v1'
                  AND ns.prompt_version IN ('stage_f2_real_v2','studio_rules_v1','classroom_rules_v1')
                  AND (
                    ns.quality_status='accepted'
                    OR (ns.quality_status='needs_review' AND ns.skill_category='其他待分类')
                  )
                ORDER BY ns.job_id, ns.normalized_skill,
                         CASE WHEN ns.quality_status='accepted' THEN 0 ELSE 1 END
                """,
                (selected_occupation,),
            ).fetchall()

        if not rows:
            raise NoValidExtractionError(
                f"Occupation {selected_occupation!r} has no valid extraction results."
            )

        sample_size = len(rows)
        user_keys = {normalize_skill(skill) for skill in cleaned_user_skills}
        skill_counts: Counter[str] = Counter()
        skill_names: dict[str, str] = {}
        skill_categories: dict[str, str] = {}
        skill_advice_eligible: dict[str, bool] = {}
        education: set[str] = set()
        experience: set[int] = set()
        certificates: dict[str, str] = {}
        normalized_by_job: dict[tuple[str,str], list[tuple[str, str, bool]]] = {}
        for normalized_row in normalized_rows:
            original = normalized_row["original_skill"]
            if normalized_row["quality_status"] == "accepted" and (
                    not original or folded(original) not in folded(normalized_row["cleaned_jd"] or "")
                    or original not in (_loads_list(normalized_row["professional_skills_json"])
                                        + _loads_list(normalized_row["soft_skills_json"]))):
                continue
            normalized_by_job.setdefault((normalized_row["source"], normalized_row["job_id"]), []).append(
                (
                    str(normalized_row["normalized_skill"]),
                    classify_career_skill(
                        str(normalized_row["skill_type"]),
                        (
                            str(normalized_row["skill_category"])
                            if normalized_row["quality_status"] == "accepted"
                            else "其他待分类"
                        ),
                    ),
                    normalized_row["quality_status"] == "accepted",
                )
            )

        for row in rows:
            per_job: dict[str, tuple[str, str, bool]] = {}
            normalized_job_skills = normalized_by_job.get((row["source"], row["job_id"]))
            use_f3_boundary = (
                row["source"] in {"boss_zhipin", "studio_synthetic"}
                or row["prompt_version"] in {"stage_f2_real_v2", "studio_rules_v1", "classroom_rules_v1"}
            )
            sources = (
                (normalized_job_skills or [])
                if use_f3_boundary
                else [
                    (skill, category, True)
                    for category, field in (
                        ("professional", "professional_skills_json"),
                        ("soft", "soft_skills_json"),
                    )
                    for skill in _loads_list(row[field])
                ]
            )
            for skill, category, advice_eligible in sources:
                key = normalize_skill(skill)
                if key and (key not in per_job or (advice_eligible and not per_job[key][2])):
                    per_job[key] = (skill, category, advice_eligible)
            for key, (name, category, advice_eligible) in per_job.items():
                skill_counts[key] += 1
                if key not in skill_names or advice_eligible:
                    skill_names[key] = name
                if key not in skill_categories or advice_eligible:
                    skill_categories[key] = category
                skill_advice_eligible[key] = (
                    skill_advice_eligible.get(key, False) or advice_eligible
                )

            if row["education"] and str(row["education"]).strip():
                education.add(str(row["education"]).strip())
            if row["experience_years_min"] is not None:
                experience.add(int(row["experience_years_min"]))
            for certificate in _loads_list(row["certificates_json"]):
                certificates.setdefault(normalize_skill(certificate), certificate)

        ordered_keys = sorted(
            skill_counts,
            key=lambda key: (-skill_counts[key], skill_names[key].casefold()),
        )
        statistics = [
            SkillStatistic(
                skill=skill_names[key],
                category=skill_categories[key],
                job_count=skill_counts[key],
                sample_size=sample_size,
                matched=key in user_keys,
            )
            for key in ordered_keys
        ]
        matched = [item.skill for item in statistics if item.matched]
        unmatched = [
            item.skill
            for item in statistics
            if not item.matched and skill_advice_eligible[normalize_skill(item.skill)]
        ]
        dataset_types = sorted({str(row["dataset_type"]) for row in rows})
        dataset_type = dataset_types[0] if len(dataset_types) == 1 else "mixed"
        sources = sorted({str(row["source"]) for row in rows})

        return CareerAnalysis(
            occupation=selected_occupation,
            dataset_type=dataset_type,
            sources=sources,
            sample_size=sample_size,
            user_skills=cleaned_user_skills,
            matched_skills=matched,
            unmatched_required_skills=unmatched,
            skill_statistics=statistics,
            education_requirements=sorted(education),
            experience_years_min_values=sorted(experience),
            certificate_requirements=sorted(certificates.values(), key=str.casefold),
            sample_warning=(
                SMALL_SAMPLE_WARNING if sample_size < SMALL_SAMPLE_THRESHOLD else None
            ),
            is_demo=dataset_type == "synthetic_demo",
            ai_processing_allowed=all(
                bool(row["llm_processing_allowed"]) for row in rows
            ),
        )


__all__ = [
    "CareerAdviceService",
    "CareerAnalysis",
    "NoValidExtractionError",
    "OccupationNotFoundError",
    "SMALL_SAMPLE_WARNING",
    "SkillStatistic",
    "classify_career_skill",
    "clean_user_skills",
    "normalize_skill",
]

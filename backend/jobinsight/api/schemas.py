from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from jobinsight.llm.career_advisor import CareerAdvicePayload


class HealthResponse(BaseModel):
    status: str
    dataset_type: str
    is_demo: bool
    sources: list[str] = Field(default_factory=list)
    database: str


class JobSummary(BaseModel):
    assessable: bool = False
    skill_count: int = 0
    experience_label: str | None = None
    education_label: str | None = None
    monthly_mid: float | None = None
    job_id: str
    source: str
    job_title: str | None = None
    company_name: str | None = None
    occupation_category: str | None = None
    city: str | None = None
    salary_raw: str | None = None
    detail_status: str
    education: str | None = None
    experience: str | None = None
    experience_years_min: int | None = None
    professional_skills: list[str] = Field(default_factory=list)
    extraction_status: str | None = None
    dataset_type: str


class JobListResponse(BaseModel):
    dataset_type: str
    is_demo: bool
    sources: list[str]
    total: int
    items: list[JobSummary]


class JobDetailResponse(BaseModel):
    classroom_url: str | None = None
    experience_check: dict[str, Any] | None = None
    education_conflict: bool = False
    skill_evidence: list[dict[str, Any]] = Field(default_factory=list)
    assessable: bool = False
    dataset_type: str
    job_id: str
    source: str
    job_title: str | None = None
    company_name: str | None = None
    industry: str | None = None
    occupation_category: str | None = None
    city: str | None = None
    salary_raw: str | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_period: str | None = None
    salary_months: int | None = None
    education: str | None = None
    experience: str | None = None
    job_description: str | None = None
    detail_status: str
    quality_status: str
    model_requested: str | None = None
    model_response: str | None = None
    extraction_status: str | None = None
    extracted_education: str | None = None
    education_normalized: str | None = None
    experience_years_min: int | None = None
    professional_skills: list[str] = Field(default_factory=list)
    soft_skills: list[str] = Field(default_factory=list)
    certificates: list[str] = Field(default_factory=list)
    original_professional_skills: list[str] = Field(default_factory=list)
    original_soft_skills: list[str] = Field(default_factory=list)
    normalized_professional_skills: list[str] = Field(default_factory=list)
    normalized_soft_skills: list[str] = Field(default_factory=list)
    review_skills: list[dict[str, Any]] = Field(default_factory=list)
    description_source: str | None = None
    normalization_version: str | None = None


class AnalyticsResponse(BaseModel):
    dataset_type: str
    is_demo: bool
    sources: list[str]
    sample_size: int | None = None
    data: Any


class CareerAdviceRequest(BaseModel):
    occupation: str = Field(min_length=1, max_length=100)
    user_skills: list[str] = Field(min_length=1, max_length=20)
    generate_ai_advice: bool = True

    @field_validator("occupation")
    @classmethod
    def clean_occupation(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("occupation must not be blank.")
        return cleaned

    @field_validator("user_skills")
    @classmethod
    def clean_skills(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("Every user skill must be a string.")
            skill = item.strip()
            if not skill:
                continue
            if len(skill) > 60:
                raise ValueError("Every user skill must be at most 60 characters.")
            key = skill.casefold()
            if key not in seen:
                cleaned.append(skill)
                seen.add(key)
        if not cleaned:
            raise ValueError("At least one non-empty user skill is required.")
        return cleaned


class CareerSkillStatistic(BaseModel):
    skill: str
    category: Literal["professional", "soft", "other"]
    job_count: int = Field(ge=1)
    sample_size: int = Field(ge=1)
    matched: bool


class PracticeStep(BaseModel):
    skill: str
    jobs: int
    review: bool
    action: str
    deliverable: str
    check: str


class CareerAdviceData(BaseModel):
    local_practice: list[PracticeStep] = Field(default_factory=list)
    occupation: str
    dataset_type: str
    sources: list[str]
    sample_size: int = Field(ge=1)
    user_skills: list[str]
    matched_skills: list[str]
    unmatched_required_skills: list[str]
    skill_statistics: list[CareerSkillStatistic]
    education_requirements: list[str]
    experience_years_min_values: list[int]
    certificate_requirements: list[str]
    sample_warning: str | None = None
    is_demo: bool
    ai_processing_allowed: bool
    ai_advice_status: Literal["not_requested", "success", "unavailable", "failed"]
    ai_advice: CareerAdvicePayload | None = None
    ai_model: str | None = None
    ai_usage: dict[str, int] | None = None
    ai_error: str | None = None
    learning_resources: dict[str, list[dict[str, str]]] = Field(default_factory=dict)


class CareerAdviceResponse(BaseModel):
    success: bool
    data: CareerAdviceData

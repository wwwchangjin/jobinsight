"""Build assessable requirements from the existing extraction evidence."""

import json
import unicodedata
from typing import Annotated
from collections import Counter, defaultdict

from fastapi import Depends, Query
from pydantic import AfterValidator, Field

from jobinsight.services.data_service import LATEST_EXTRACTION_JOIN, NORMALIZATION_VERSION, JobDataService
from .store import Payload, Problem, Store, now, uid

from jobinsight.skill_keys import canonical, folded
from jobinsight.insight.target import PersonalTarget, SOURCE as PERSONAL, safe_label


def clean_skills(skills):
    unique = {}
    for skill in skills:
        key = canonical(skill)
        if key:
            unique.setdefault(key, unicodedata.normalize("NFKC", skill).strip())
    return list(unique.values())


def skill_weight(skill):
    return 2 if skill["type"] == "professional" else 1


def coverage_percent(earned, possible):
    # Nearest tenth, with halves rounded up. The interactive preview uses the same rule.
    return (2000 * earned + possible) // (2 * possible) / 10 if possible else 0.0


def catalog_jobs(catalog, job_id=None, source=None, *, include_mentions=False):
    """A skill counts once per posting. Raw extraction fallback is synthetic only."""
    with catalog.connect() as db:
        rows = db.execute(
            f"""
            SELECT j.id AS row_id, j.source, j.job_id AS id, j.job_title AS title,
                   j.company_name AS company, j.city, j.industry, j.occupation_category AS category,
                   j.detail_status AS detailStatus, ds.dataset_type, ds.llm_processing_allowed,
                   e.prompt_version, e.professional_skills_json, e.soft_skills_json, c.cleaned_jd,
                   n.normalized_skill, n.original_skill, n.skill_type, n.skill_category
            FROM jobs j JOIN data_sources ds ON ds.name=j.source
            {LATEST_EXTRACTION_JOIN}
            LEFT JOIN cleaned_job_descriptions c ON c.id=(
                SELECT id FROM cleaned_job_descriptions WHERE source=j.source AND job_id=j.job_id
                ORDER BY updated_at DESC,id DESC LIMIT 1
            ) AND c.cleaning_status='clean'
            LEFT JOIN normalized_skills n ON n.job_db_id=j.id AND n.extraction_id=e.id
                AND n.source=j.source AND n.job_id=j.job_id AND e.job_db_id=j.id
                AND n.prompt_version=e.prompt_version
                AND (n.prompt_version='stage_f2_real_v2' OR
                     (n.prompt_version='studio_rules_v1' AND ds.dataset_type='synthetic_demo') OR
                     (n.prompt_version='classroom_rules_v1' AND j.source='beijing_open_20251201'
                      AND ds.dataset_type='historical_open_data'))
                AND n.normalization_version=? AND n.quality_status='accepted'
            WHERE ds.display_allowed=1 AND (? IS NULL OR j.job_id=?)
                AND (? IS NULL OR j.source=?) ORDER BY j.id,n.id
        """,
            (NORMALIZATION_VERSION, job_id, job_id, source, source),
        ).fetchall()
    jobs, requirements = {}, defaultdict(dict)
    for row in rows:
        key = row["row_id"]
        if key not in jobs:
            jobs[key] = {
                k: row[k]
                for k in (
                    "row_id",
                    "source",
                    "id",
                    "title",
                    "company",
                    "city",
                    "industry",
                    "category",
                    "detailStatus",
                    "llm_processing_allowed",
                )
            }
            jobs[key]["title"] = row["title"] or "未命名岗位"
        if row["detailStatus"] != "full_jd":
            continue
        raw = {kind: JobDataService._loads(row[kind + "_skills_json"]) for kind in ("professional", "soft")}
        if row["dataset_type"] == "synthetic_demo" and row["prompt_version"] != "studio_rules_v1":
            pairs = [(name, kind) for kind, names in raw.items() for name in names]
        elif (
            row["original_skill"]
            and row["original_skill"] in raw["professional"] + raw["soft"]
            and folded(row["original_skill"]) in folded(row["cleaned_jd"] or "")
        ):
            pairs = [(row["normalized_skill"], row["skill_type"])]
        else:
            continue
        for name, kind in pairs:
            alias = canonical(name)
            if alias:
                requirement = dict(name=name, canonicalKey=alias, type=kind, weight=None)
                if include_mentions:
                    requirement["mention"] = row["original_skill"] or name
                    requirement["group"] = row["skill_category"] or "未分类"
                requirements[key].setdefault(alias, requirement)
    for key, job in jobs.items():
        job["skills"] = sorted(requirements[key].values(), key=lambda s: s["canonicalKey"])
    return list(jobs.values())


def public_job(job):
    return {k: v for k, v in job.items() if k not in {"row_id", "llm_processing_allowed"}}


class AssessmentRequest(Payload):
    jobId: str | None = Field(default=None, min_length=1, max_length=512)
    personal: PersonalTarget | None = None
    prioritySkills: list[Annotated[str, Field(min_length=1, max_length=160)]] = Field(
        default_factory=list, max_length=6
    )
    source: str | None = Field(default=None, max_length=120)
    resumeSkills: (
        list[Annotated[str, Field(min_length=1, max_length=160), AfterValidator(safe_label)]] | None
    ) = Field(default=None, min_length=1, max_length=200)


def install(router, store: Store):
    auth = Depends(store.owner)

    @router.get("/assessment-jobs")
    def available_jobs():
        return [public_job(job) for job in catalog_jobs(store.catalog) if job["skills"]]

    @router.get("/analytics/skill-demand")
    def demand(limit: int = Query(10, ge=1, le=100)):
        jobs = catalog_jobs(store.catalog)
        counts, names = Counter(), {}
        for job in jobs:
            for skill in job["skills"]:
                key = skill["canonicalKey"]
                counts[key] += 1
                names.setdefault(key, skill["name"])
        covered = sum(bool(j["skills"]) for j in jobs)
        return dict(
            total=len(counts),
            limit=limit,
            totalJobs=len(jobs),
            jobsWithSkills=covered,
            jobsWithoutSkills=len(jobs) - covered,
            jobSkillCount=sum(counts.values()),
            items=[dict(name=names[k], canonicalKey=k, jobCount=v) for k, v in counts.most_common(limit)],
        )

    @router.get("/categories")
    def categories():
        groups = JobDataService(store.catalog).occupations()["data"]
        return dict(
            total=len(groups),
            items=[dict(id=g["label"], name=g["label"], jobCount=g["count"]) for g in groups],
        )

    @router.post("/assessments", status_code=201)
    def assess(data: AssessmentRequest, owner: str = auth):
        if data.personal:
            if data.jobId or data.source or not data.resumeSkills:
                raise Problem(422, "invalid_target")
            confirmed = data.personal.job()
            job = {
                key: confirmed[key]
                for key in (
                    "id",
                    "source",
                    "title",
                    "category",
                    "city",
                    "company",
                    "industry",
                    "detailStatus",
                    "skills",
                )
            }
        else:
            if not data.jobId or data.source == PERSONAL:
                raise Problem(422, "unprocessable_request")
            matches = catalog_jobs(store.catalog, data.jobId, data.source)
            if not matches:
                raise Problem(404, "not_found")
            if len(matches) > 1:
                raise Problem(409, "conflict")
            job = public_job(matches[0])
        from_resume = data.resumeSkills is not None
        skills = (
            clean_skills(data.resumeSkills) if from_resume else json.loads(store.account(owner)["skills"])
        )
        if not job["skills"] or not skills:
            raise Problem(422, "unprocessable_request")
        known = {canonical(s) for s in skills}
        matched, missing = [], []
        for skill in job["skills"]:
            (matched if skill["canonicalKey"] in known else missing).append(skill["name"])
        result = dict(
            id=uid(),
            targetJob=job,
            inputSkills=skills,
            matchedSkills=matched,
            missingSkills=missing,
            algorithmVersion="skill-set-v1",
            createdAt=now(),
            explanation="按技能别名和规范化名称比对。未匹配仅表示当时的档案未列出该技能，不能据此判断胜任度。",
        )
        if data.prioritySkills:
            gaps = {canonical(skill): skill for skill in missing}
            requested = list(dict.fromkeys(canonical(s) for s in data.prioritySkills))
            if not from_resume or not set(requested).issubset(gaps):
                raise Problem(422, "invalid_priority")
            result["prioritySkills"] = [gaps[key] for key in requested]
        if from_resume:
            total = sum(skill_weight(s) for s in job["skills"])
            earned = sum(skill_weight(s) for s in job["skills"] if s["canonicalKey"] in known)
            result.update(
                algorithmVersion="weighted-skill-coverage-v1",
                inputSource="resume",
                coverage=coverage_percent(earned, total),
                explanation="仅使用本次核对的简历技能。专业技能 2 分，通用能力 1 分。未匹配表示简历未体现，不代表不具备。",
            )
        if data.personal:
            result["explanation"] += "岗位要求由本人核对，仅用于个人评估和本地计划。"
        with store.private.connect() as db:
            store.insert(db, owner, "assessment", result)
        return result

    @router.get("/assessments/history")
    def history(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), owner: str = auth):
        return store.page(owner, "assessment", limit, offset)

    @router.get("/assessments/{record_id}")
    def assessment(record_id: str, owner: str = auth):
        return store.read(owner, "assessment", record_id)[0]

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from jobinsight.api.schemas import (
    AnalyticsResponse,
    CareerAdviceRequest,
    CareerAdviceResponse,
    HealthResponse,
    JobDetailResponse,
    JobListResponse,
)
from jobinsight import career
from jobinsight.career.store import Problem, authorization_header
from jobinsight.insight import api as insights
from jobinsight.insight.learning import resources, suggested_practice
from jobinsight.insight import evidence
from jobinsight.insight.target import safe_label
from jobinsight.config import PROJECT_ROOT, get_database_path, load_project_env
from jobinsight.db import Database
from jobinsight.llm import (
    CareerAdviceValidationError,
    CareerAdvisor,
    DeepSeekAPIError,
    DeepSeekClient,
    MissingAPIKeyError,
)
from jobinsight.services import (
    CareerAdviceService,
    NoValidExtractionError,
    OccupationNotFoundError,
)
from jobinsight.services.data_service import JobDataService


def _default_database_path() -> Path:
    load_project_env()
    configured = os.getenv("JOBINSIGHT_API_DB_PATH")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() else PROJECT_ROOT / path
    return get_database_path()


def _resolve_database_path(value: str | Path | None) -> Path:
    candidate = Path(value) if value is not None else _default_database_path()
    path = candidate if candidate.is_absolute() else PROJECT_ROOT / candidate
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(
            f"JobInsight API database does not exist: {path}. "
            "Set JOBINSIGHT_DB_PATH or JOBINSIGHT_API_DB_PATH to an existing SQLite file."
        )
    return path


def create_app(
    database_path: str | Path | None = None,
    *,
    planning_client_factory: Callable[[str], Any] | None = None,
    career_client_factory: Callable[[], Any] | None = None,
) -> FastAPI:
    database = Database(_resolve_database_path(database_path))
    service = JobDataService(database)
    career_service = CareerAdviceService(database)
    application = FastAPI(
        title="JobInsight API",
        version="0.3.0",
        description="Authorized recruitment analytics backed by SQLite.",
    )
    extra_origins = [
        origin.strip() for origin in os.getenv("JOBINSIGHT_CORS_ORIGINS", "").split(",") if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", *extra_origins],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        expose_headers=["X-Search-Mode"],
        allow_headers=["*"],
    )

    workspace = career.install(application, database, planning_client_factory)
    insights.install(application, workspace, planning_client_factory)

    def server_ai_advice_allowed(http_request: Request, authorization: str | None) -> bool:
        host = (http_request.client.host if http_request.client else "") or ""
        forwarded = (http_request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        real_ip = (http_request.headers.get("x-real-ip") or "").strip()
        local = {"127.0.0.1", "::1"}
        if (
            host in local | {"testserver", "testclient"}
            and forwarded in {"", *local}
            and real_ip in {"", *local}
        ):
            return True
        if authorization:
            try:
                workspace.owner(authorization)
                return True
            except Problem:
                return False
        return False

    @application.get("/api/health", response_model=HealthResponse)
    def health() -> dict:
        metadata = service.dataset_metadata()
        return {"status": "ok", **metadata}

    @application.get("/api/jobs", response_model=JobListResponse)
    def jobs(
        response: Response,
        hybrid: bool = False,
        city: str | None = Query(None, max_length=100),
        education: str | None = Query(None, max_length=100),
        assessable: bool = False,
        full_only: bool = False,
        origin: Literal["beijing", "boss"] | None = None,
        entry: bool = False,
        skill: str | None = Query(None, max_length=160),
        sort: Literal["default", "salary", "skills", "recent"] = "default",
        search: str | None = Query(default=None, max_length=100),
        occupation: str | None = Query(default=None, max_length=100),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        ranked = None
        mode = "keyword"
        if hybrid and search and search.strip():
            ranked = career.search.rank(workspace, search.strip(), occupation)
            mode = "hybrid" if ranked is not None else "keyword-fallback"
        response.headers["X-Search-Mode"] = mode
        pool = evidence.load_jobs(database)
        if origin:
            source_name = "boss_zhipin" if origin == "boss" else "beijing_open_20251201"
            pool = [job for job in pool if job["source"] == source_name]
        ranked = evidence.search_catalog(
            pool, search, city, education, assessable, skill, entry, sort, ranked, full_only=full_only
        )
        result = service.list_jobs(occupation=occupation, limit=limit, offset=offset, ranked=ranked)
        lookup = {(j["source"], j["id"]): j for j in pool}
        for row in result["items"]:
            if job := lookup.get((row["source"], row["job_id"])):
                row.update(
                    assessable=bool(job["skills"]),
                    skill_count=len(job["skills"]),
                    monthly_mid=evidence.monthly(job),
                    education_label="标注冲突" if job["educationConflict"] else job["education"],
                    experience_label="标注冲突"
                    if job["experience"]["conflict"]
                    else job["experience"]["label"],
                    professional_skills=[s["name"] for s in job["skills"] if s["type"] == "professional"],
                )
        return result

    @application.get("/api/jobs/{job_id}", response_model=JobDetailResponse)
    def job_detail(job_id: str, source: str | None = None) -> dict:
        item = service.get_job(job_id, source)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found in displayable data.")
        requirements = evidence.load_jobs(database, job_id, item["source"])
        item["assessable"] = bool(requirements and requirements[0]["skills"])
        if requirements:
            record = requirements[0]
            item.update(
                experience_check=record["experience"],
                education_conflict=record["educationConflict"],
                education_normalized=record["education"],
                skill_evidence=record["skills"],
            )
            if item.get("job_description"):
                item["job_description"] = evidence.redact(item["job_description"])
        return item

    @application.get("/api/analytics/overview", response_model=AnalyticsResponse)
    def overview() -> dict:
        return service.overview()

    @application.get("/api/analytics/skills", response_model=AnalyticsResponse)
    def skills(
        limit: int = Query(default=20, ge=1, le=100),
        occupation: str | None = Query(default=None, max_length=100),
        skill_type: str | None = Query(default=None, pattern="^(professional|soft)$"),
    ) -> dict:
        return service.skills(limit, occupation=occupation, skill_type=skill_type)

    @application.get("/api/analytics/skill-categories", response_model=AnalyticsResponse)
    def skill_categories(occupation: str | None = Query(default=None, max_length=100)) -> dict:
        return service.skill_categories(occupation=occupation)

    @application.get("/api/analytics/skills-by-occupation", response_model=AnalyticsResponse)
    def skills_by_occupation(limit: int = Query(default=5, ge=1, le=20)) -> dict:
        return service.skills_by_occupation(limit=limit)

    @application.get("/api/analytics/skill-coverage", response_model=AnalyticsResponse)
    def skill_coverage() -> dict:
        return service.skill_coverage()

    @application.get("/api/analytics/education", response_model=AnalyticsResponse)
    def education() -> dict:
        return service.education()

    @application.get("/api/analytics/experience", response_model=AnalyticsResponse)
    def experience() -> dict:
        return service.experience()

    @application.get("/api/analytics/occupations", response_model=AnalyticsResponse)
    def occupations() -> dict:
        return service.occupations()

    @application.post(
        "/api/career/advice", response_model=CareerAdviceResponse, openapi_extra={"security": [{}]}
    )
    def career_advice(
        http_request: Request,
        request: CareerAdviceRequest,
        key: str | None = Header(None, alias="X-DeepSeek-API-Key"),
        authorization: str = Depends(authorization_header),
    ) -> dict:
        try:
            analysis = career_service.analyze(request.occupation, request.user_skills)
        except OccupationNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到该职业的可用岗位，请刷新后重新选择。") from exc
        except NoValidExtractionError as exc:
            raise HTTPException(status_code=409, detail="该职业暂无有效的技能抽取样本，请选择其他职业。") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        data = analysis.as_dict()
        data["local_practice"] = suggested_practice(analysis)
        focus = list((data["unmatched_required_skills"] or data["matched_skills"])[:30])
        for step in data["local_practice"]:
            if step["skill"] not in focus:
                focus.append(step["skill"])
        data["learning_resources"] = {skill: resources(skill) for skill in focus}
        data.update(
            {
                "ai_advice_status": "not_requested",
                "ai_advice": None,
                "ai_model": None,
                "ai_usage": None,
                "ai_error": None,
            }
        )
        if not request.generate_ai_advice:
            return {"success": True, "data": data}
        if not analysis.ai_processing_allowed:
            data.update(
                {
                    "ai_advice_status": "unavailable",
                    "ai_error": "当前数据来源未授权用于第三方模型处理，已仅返回规则分析。",
                }
            )
            return {"success": True, "data": data}

        try:
            for label in request.user_skills:
                safe_label(label)
        except ValueError:
            raise HTTPException(status_code=422, detail="请先从技能中移除联系方式、网址或密钥。") from None
        if key is not None and (not re.fullmatch(r"[!-~]{1,512}", key) or "=" in key):
            raise HTTPException(status_code=400, detail="个人密钥格式不正确，请只填密钥值。")
        if key is None and not server_ai_advice_allowed(http_request, authorization):
            data.update(
                {
                    "ai_advice_status": "unavailable",
                    "ai_error": "公网环境下生成 AI 建议需要先登录，或在本页填写个人 DeepSeek 密钥。",
                }
            )
            return {"success": True, "data": data}
        try:
            if key:
                client = (
                    planning_client_factory(key)
                    if planning_client_factory
                    else DeepSeekClient(
                        api_key=key, base_url="https://api.deepseek.com", timeout_seconds=65, max_retries=0
                    )
                )
            else:
                client = career_client_factory() if career_client_factory else DeepSeekClient(max_retries=0)
            advice, model, usage = CareerAdvisor(client).generate(analysis)
        except MissingAPIKeyError:
            data.update(
                {
                    "ai_advice_status": "unavailable",
                    "ai_error": "AI 建议暂不可用：未配置 DEEPSEEK_API_KEY。",
                }
            )
        except (DeepSeekAPIError, CareerAdviceValidationError) as exc:
            data.update(
                {
                    "ai_advice_status": "failed",
                    "ai_error": (
                        "模型请求未成功，请检查个人密钥和服务可用性。"
                        if key
                        else "AI 建议生成失败：" + evidence.redact(str(exc)).partition(":")[0][:96]
                    ),
                }
            )
        except Exception as exc:  # Keep deterministic gap analysis available.
            data.update(
                {
                    "ai_advice_status": "failed",
                    "ai_error": (f"AI 建议生成失败，技能差距分析仍可使用。（{exc.__class__.__name__}）"),
                }
            )
        else:
            for item in advice.learning_priorities:
                data["learning_resources"][item.skill] = resources(item.skill)
            data.update(
                {
                    "ai_advice_status": "success",
                    "ai_advice": advice.model_dump(),
                    "ai_model": model,
                    "ai_usage": usage.as_dict(),
                }
            )
        return {"success": True, "data": data}

    return application


app = create_app()

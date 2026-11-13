from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from jobinsight.api.schemas import (
    AnalyticsResponse,
    CareerAdviceRequest,
    CareerAdviceResponse,
    HealthResponse,
    JobDetailResponse,
    JobListResponse,
)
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
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @application.get("/api/health", response_model=HealthResponse)
    def health() -> dict:
        metadata = service.dataset_metadata()
        return {"status": "ok", **metadata}

    @application.get("/api/jobs", response_model=JobListResponse)
    def jobs(
        search: str | None = Query(default=None, max_length=100),
        occupation: str | None = Query(default=None, max_length=100),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict:
        return service.list_jobs(
            search=search, occupation=occupation, limit=limit, offset=offset
        )

    @application.get("/api/jobs/{job_id}", response_model=JobDetailResponse)
    def job_detail(job_id: str) -> dict:
        item = service.get_job(job_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Job not found in displayable data.")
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

    @application.post("/api/career/advice", response_model=CareerAdviceResponse)
    def career_advice(request: CareerAdviceRequest) -> dict:
        try:
            analysis = career_service.analyze(request.occupation, request.user_skills)
        except OccupationNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except NoValidExtractionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        data = analysis.as_dict()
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
            client = (
                career_client_factory()
                if career_client_factory is not None
                else DeepSeekClient()
            )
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
                    "ai_error": f"AI 建议生成失败：{exc}",
                }
            )
        except Exception as exc:  # Keep deterministic gap analysis available.
            data.update(
                {
                    "ai_advice_status": "failed",
                    "ai_error": (
                        "AI 建议生成失败，技能差距分析仍可使用。"
                        f"（{exc.__class__.__name__}）"
                    ),
                }
            )
        else:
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

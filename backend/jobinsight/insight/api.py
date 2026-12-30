"""Application endpoints for the evidence explorer and local experiments."""

import os
import threading
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from jobinsight.career.store import Payload, Problem, authorization_header
from . import agent, batch, evidence, learning, question, quality, resume, studio, target
from .index import Knowledge
from .evaluation import retrieval_check


BINARY_UPLOAD = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


class Replay(Payload):
    budget: int = Field(default=16, ge=1, le=64)
    strategy: Literal["adaptive", "sequential"] = "adaptive"
    scenario: Literal["normal", "retry", "limited"] = "normal"
    compare: bool = False


def install(app, workspace, qa_factory=None):
    router = APIRouter(prefix="/api")
    catalog = workspace.catalog
    studio_lock = threading.Lock()
    knowledge = Knowledge(workspace.private)

    @router.post("/insight/ask")
    def ask(data: question.Question, key: str | None = Header(None, alias="X-DeepSeek-API-Key")):
        return question.answer(evidence.load_jobs(catalog), knowledge, data, key, qa_factory)

    @app.middleware("http")
    async def private_data(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @router.get("/insight/quality")
    def quality_report():
        report = quality.provenance(catalog)
        report["retrieval"] = retrieval_check(evidence.load_jobs(catalog), knowledge)
        return report

    @router.get("/insight/reviews", openapi_extra={"security": [{}]})
    def reviews(
        kind: Literal["skill", "experience", "education", "cleaning"] | None = None,
        state: Literal["pending", "agree", "reject", "unsure"] | None = None,
        occupation: str | None = Query(None, max_length=100),
        offset: int = Query(0, ge=0),
        limit: int = Query(10, ge=1, le=40),
        authorization: str = Depends(authorization_header),
    ):
        owner = workspace.owner(authorization) if authorization else None
        return quality.review_page(workspace, owner, kind, state, offset, limit, occupation)

    @router.put("/insight/reviews")
    def save(data: quality.Review, owner: str = Depends(workspace.owner)):
        return quality.save_review(workspace, owner, data)

    @router.get("/insight/market")
    def overview(
        occupation: str | None = Query(None, max_length=100), city: str | None = Query(None, max_length=100)
    ):
        jobs = evidence.load_jobs(catalog)
        selected = [
            j
            for j in jobs
            if (not occupation or j["category"] == occupation) and (not city or j["city"] == city)
        ]
        return evidence.market(selected)

    @router.get("/insight/associations")
    def associations(
        skill: str | None = Query(None, max_length=160), occupation: str | None = Query(None, max_length=100)
    ):
        return evidence.associations(evidence.load_jobs(catalog), skill, occupation)

    @router.post("/learning/library")
    def library(data: learning.LibrarySearch):
        return learning.library(data)

    @router.post("/learning/resources")
    def resources(data: learning.Selection):
        return {skill: learning.resources(skill) for skill in data.skills}

    def parse(data, kind):
        document = resume.read_document(data, kind)
        return resume.extract(document, evidence.catalog_jobs(catalog))

    async def bounded_upload(request, kind, process, guard, max_bytes, size_error):
        if request.headers.get("content-type", "").split(";")[0].lower() != "application/octet-stream":
            raise Problem(415, "unsupported_format")
        size = request.headers.get("content-length", "0")
        if not size.isdecimal() or len(size) > 10 or int(size) > max_bytes:
            raise Problem(413, size_error)
        if not guard.acquire(blocking=False):
            raise Problem(429, "parser_busy")
        try:
            buffer = bytearray()
            async for chunk in request.stream():
                if len(buffer) + len(chunk) > max_bytes:
                    raise Problem(413, size_error)
                buffer.extend(chunk)
            return await run_in_threadpool(process, buffer, kind)
        finally:
            guard.release()

    @router.post("/resume/parse/{kind}", openapi_extra=BINARY_UPLOAD)
    async def parse_resume(kind: str, request: Request):
        if kind not in resume.FORMATS:
            raise Problem(415, "unsupported_format")
        return await bounded_upload(request, kind, parse, resume.LIMIT, resume.MAX_BYTES, "file_too_large")

    def read_batch(data, kind):
        return batch.parse_file(data, kind, evidence.catalog_jobs(catalog))

    @router.post("/resume/postings/{kind}", openapi_extra=BINARY_UPLOAD)
    async def parse_postings(kind: Literal["csv", "json"], request: Request):
        return await bounded_upload(
            request, kind, read_batch, batch.LIMIT, batch.MAX_BYTES, "table_too_large"
        )

    @router.post("/resume/compare-list")
    def batch_match(data: batch.Rank):
        return batch.rank(data)

    @router.post("/resume/target")
    def personal_target(data: target.TargetText):
        return target.preview(data, evidence.catalog_jobs(catalog))

    @router.post("/resume/match")
    def resume_match(data: resume.MatchRequest):
        return resume.match(evidence.load_jobs(catalog), data)

    last_agent = agent.previous_public_run()

    @router.get("/studio/agent")
    def agent_info():
        return dict(
            configured=bool(os.getenv("DEEPSEEK_API_KEY", "").strip()),
            batches=len(agent.discover()),
            latest=(
                {**last_agent, "audit": agent.snapshot_counts(last_agent, catalog)} if last_agent else None
            ),
            online=os.getenv("JOBINSIGHT_DEMO_MODE") != "1",
        )

    @router.post("/studio/agent")
    def agent_run(data: agent.Task, request: Request, consent: str = Header("", alias="X-JobInsight-Run")):
        nonlocal last_agent
        # A web page on another origin must never spend the local model budget.
        if (
            consent != "agent"
            or request.url.hostname not in ("127.0.0.1", "localhost", "testserver")
            or not request.client
            or request.client.host not in ("127.0.0.1", "::1", "testclient")
            or request.headers.get("origin")
            not in (None, str(request.base_url).rstrip("/"), "http://localhost:5173", "http://127.0.0.1:5173")
        ):
            raise Problem(403, "agent_local_only")
        if not studio_lock.acquire(blocking=False):
            raise Problem(429, "studio_busy")
        try:
            last_agent = agent.run(data, catalog)
            return last_agent
        except (OSError, ValueError):
            raise Problem(503, "studio_unavailable") from None
        finally:
            studio_lock.release()

    @router.post("/studio/replay")
    def replay(data: Replay):
        if not studio_lock.acquire(blocking=False):
            raise Problem(429, "studio_busy")
        try:
            options = data.model_dump(exclude={"compare"})
            result = studio.replay(**options)
            if data.compare:
                options["strategy"] = "sequential" if data.strategy == "adaptive" else "adaptive"
                run = studio.replay(**options)
                result["comparison"] = {
                    key: run[key]
                    for key in ("strategy", "coverage", "clean", "covered", "requests", "stop", "details")
                }
            return result
        except (OSError, ValueError):
            raise Problem(503, "studio_unavailable") from None
        finally:
            studio_lock.release()

    app.include_router(router)

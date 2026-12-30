"""JobInsight career workspace."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler

from . import history, identity, market, planning, search
from .store import Problem, Store


def install(app, catalog, planning_factory=None):
    store = Store(catalog)
    router = APIRouter(prefix="/api")
    identity.install(router, store)
    market.install(router, store)
    planning.install(router, store, planning_factory)
    history.install(router, store)
    search.install(router, store)
    app.include_router(router)

    @app.exception_handler(Problem)
    async def safe_error(request, exc):
        return JSONResponse(
            {"error": exc.code}, status_code=exc.status,
            headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None,
        )

    @app.exception_handler(RequestValidationError)
    async def safe_input(request, exc):
        if request.url.path.startswith(
            (
                "/api/auth/",
                "/api/profile",
                "/api/users/",
                "/api/career-plans",
                "/api/assessments",
                "/api/career-records/",
                "/api/learning-tasks/",
                "/api/insight/",
                "/api/resume/",
                "/api/studio/",
                "/api/learning/",
                "/api/career/advice",
            )
        ):
            return JSONResponse({"error": "unprocessable_request"}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    return store

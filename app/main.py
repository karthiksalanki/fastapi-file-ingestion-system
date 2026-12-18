"""Application factory."""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api import files, ingestion, pages
from app.config import Settings, get_settings
from app.database import create_database
from app.errors import AppError
from app.logging_config import configure_logging
from app.services.mirror import Mirror
from app.services.pipeline import Pipeline
from app.services.renderer import Renderer
from app.services.s3 import S3Storage

logger = logging.getLogger("app.http")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        engine, sessions = create_database(settings.database_url)
        renderer = Renderer(settings.render_timeout_ms, settings.max_interactions)
        app.state.settings = settings
        app.state.sessions = sessions
        app.state.pipeline = Pipeline(
            sessions,
            S3Storage(settings),
            Mirror(settings.workspace_dir),
            renderer,
            settings.s3_concurrency,
        )
        try:
            yield
        finally:
            await renderer.close()
            await engine.dispose()

    app = FastAPI(
        title="File Ingestion & HTML Content Extraction System",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def log_requests(request: Request, call_next) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        started = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        logger.info(
            "request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message)

    @app.exception_handler(SQLAlchemyError)
    async def handle_database_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("database error", exc_info=exc)
        return _error(503, "database_error", "Database unavailable. Were migrations applied?")

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled error", exc_info=exc)
        return _error(500, "internal_error", "Unexpected server error")

    @app.get("/health", tags=["health"])
    async def health(request: Request) -> dict[str, str]:
        async with request.app.state.sessions() as db:
            await db.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(ingestion.router)
    app.include_router(files.router)
    app.include_router(pages.router)
    return app


app = create_app()

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.health import router as readiness_router
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import (
    configure_logging,
    current_request_id,
    end_request,
    log_event,
    privacy_counters,
    request_id_from,
    route_template,
    start_request,
)
from app.core.metrics import metrics
from app.jobs.privacy_counts import privacy_flush_loop
from app.jobs.purge_chats import purge_loop
from app.services import readiness

logger = logging.getLogger("fitpilot.http")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    readiness.load_runtime_data()  # fail at boot if the image lacks the catalogue or nutrition data
    settings = get_settings()
    purge: asyncio.Task[None] | None = None
    if settings.chat_purge_enabled:  # 90-day chat retention: now, then daily (ADR-0014 §6)
        purge = asyncio.create_task(purge_loop(settings.chat_purge_interval_s))
    # the hourly privacy.counts line, written outside any request (core/logging.py)
    flusher = asyncio.create_task(privacy_flush_loop(privacy_counters))
    yield
    for task in (purge, flusher):
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    privacy_counters.flush()  # the unlinked counts of the last, unfinished window


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(title="FitPilot AI API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        ctx_token = start_request(request_id_from(request.headers.get("x-request-id")))
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = current_request_id() or ""
            return response
        finally:
            # Unmatched paths are attacker/bug controlled and may carry PII: never log them.
            route = (
                route_template(request.url.path, request.path_params)
                if request.scope.get("route") is not None
                else "unmatched"
            )
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            log_event(
                logger,
                "http.request",
                method=request.method,
                route=route,
                status=status,
                duration_ms=duration_ms,
            )
            metrics.record_http(request.method, route, status, duration_ms)  # FR-13, no ids
            end_request(ctx_token)

    @app.get("/health", tags=["ops"])
    def health() -> dict[str, str | None]:
        # `release` is the deployed commit (public repo), so deploy.yml can tell the new build
        # from the old one; None locally.
        return {"status": "ok", "env": settings.fitpilot_env, "release": settings.release}

    app.include_router(readiness_router)
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()

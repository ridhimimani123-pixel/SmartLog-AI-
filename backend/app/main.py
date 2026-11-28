"""FastAPI + Socket.IO application factory.

``app`` is a ``socketio.ASGIApp`` wrapping the FastAPI app, so ``uvicorn
app.main:app`` serves REST at ``/api/v1`` and realtime at ``/socket.io`` from one
process. The trained pipeline is loaded once during startup and every inference
runs in the threadpool.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import socketio
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.db import models as db_models  # noqa: F401 - registers every table
from app.db.base import Base, create_engine_for, session_factory
from app.db.seed import seed_database
from app.realtime import bind_loop
from app.realtime import configure as configure_realtime
from app.realtime import sio
from app.services.demo import DemoState
from app.services.demo import stop as stop_demo
from app.services.simulator import SimulatorState
from app.services.simulator import status as simulator_status
from app.services.simulator import stop as stop_simulator

log = logging.getLogger("smartlog.api")

EXEMPT_RATE_LIMIT = {"/", "/health", "/ready", "/docs", "/redoc", "/openapi.json"}


def create_app(settings: Settings | None = None, pipeline=None) -> socketio.ASGIApp:
    settings = settings or get_settings()
    setup_logging()
    configure_realtime(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_engine_for(settings.database_url)
        Base.metadata.create_all(engine)
        app.state.engine = engine
        app.state.sessionmaker = session_factory(engine)

        if settings.seed_on_startup:
            session = app.state.sessionmaker()
            try:
                seed_database(session, settings)
            finally:
                session.close()

        if pipeline is not None:
            app.state.pipeline = pipeline
        else:
            from app.ml.registry import build_pipeline

            app.state.pipeline = await run_in_threadpool(build_pipeline)

        app.state.simulator = SimulatorState(interval=settings.simulator_interval_seconds)
        app.state.simulator_rng = random.Random(7)
        app.state.demo = DemoState()
        app.state.rate_buckets = {}
        bind_loop(asyncio.get_running_loop())
        log.info(
            "api ready",
            extra={
                "event": "startup",
                "path": settings.database_url,
                "status": 200,
            },
        )
        try:
            yield
        finally:
            if app.state.simulator.running:
                await stop_simulator(app)
            if app.state.demo.running:
                await stop_demo(app)
            engine.dispose()
            log.info("api stopped", extra={"event": "shutdown"})

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Intelligent incident classification with a hybrid rules + SBERT + OOD pipeline. "
            "Every analytics number is computed from the database; model metrics are served "
            "verbatim from artifacts/metrics.json."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )
    app.state.settings = settings
    app.state.pipeline = None
    app.state.simulator = SimulatorState(interval=settings.simulator_interval_seconds)
    app.state.demo = DemoState()
    app.state.rate_buckets = {}

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        limit = settings.rate_limit_per_minute
        if limit > 0 and request.url.path not in EXEMPT_RATE_LIMIT:
            key = request.client.host if request.client else "unknown"
            buckets: dict[str, deque] = request.app.state.rate_buckets
            bucket = buckets.setdefault(key, deque())
            now = time.monotonic()
            while bucket and now - bucket[0] > 60.0:
                bucket.popleft()
            if len(bucket) >= limit:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "rate limit exceeded, try again shortly"},
                )
            bucket.append(now)
        return await call_next(request)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        started = time.perf_counter()
        response = await call_next(request)
        duration = (time.perf_counter() - started) * 1000
        response.headers["x-request-id"] = request_id
        log.info(
            "request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": round(duration, 2),
            },
        )
        return response

    @app.get("/", tags=["ops"])
    def root() -> dict:
        return {
            "app": settings.app_name,
            "version": settings.app_version,
            "docs": "/docs",
            "api": settings.api_prefix,
            "realtime": "/socket.io",
        }

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {
            "status": "ok",
            "app": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    @app.get("/ready", tags=["ops"])
    def ready() -> JSONResponse:
        pipeline_ready = app.state.pipeline is not None
        payload = {
            "status": "ready" if pipeline_ready else "not_ready",
            "model_loaded": pipeline_ready,
            "database": settings.database_url.split("///")[-1],
        }
        return JSONResponse(status_code=200 if pipeline_ready else 503, content=payload)

    app.include_router(api_router, prefix=settings.api_prefix)

    socket_app = socketio.ASGIApp(sio, other_asgi_app=app, socketio_path="socket.io")
    socket_app.fastapi_app = app  # convenience for tests and introspection
    return socket_app


app = create_app()

"""FastAPI application factory, lifespan, middleware, and router wiring."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
import logging
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from fraudshield.api.dependencies import ServiceContainer, build_container
from fraudshield.api.v1.router import api_v1_router
from fraudshield.api.v1.routes.health import router as health_router
from fraudshield.core.config import Settings, get_settings
from fraudshield.core.exceptions import register_exception_handlers
from fraudshield.core.logging import configure_logging, request_id_ctx

logger = logging.getLogger("fraudshield.api")


def create_app(
    settings: Settings | None = None,
    container: ServiceContainer | None = None,
) -> FastAPI:
    """Create and configure the FraudShield AI FastAPI application."""
    configure_logging()
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if container is not None:
            app.state.container = container
        elif not hasattr(app.state, "container"):
            app.state.container = build_container(cfg)
        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.start()
        app.state.container.outbox_publisher.start()
        app.state.container.sse_broadcaster.ensure_started()
        logger.info("FraudShield AI API started (version=%s, local_mode=%s)", cfg.APP_VERSION, cfg.LOCAL_MODE)
        yield
        await app.state.container.sse_broadcaster.stop()
        app.state.container.outbox_publisher.stop(drain=True)
        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.stop(drain=True)
        logger.info("FraudShield AI API shutting down")

    app = FastAPI(
        title=cfg.APP_NAME,
        version=cfg.APP_VERSION,
        description="Enterprise Hybrid Financial Fraud Detection Platform (Components 1–3)",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def correlation_id_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        token = request_id_ctx.set(req_id)
        try:
            response: Response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            request_id_ctx.reset(token)

    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_v1_router)
    return app


app = create_app()

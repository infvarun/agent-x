import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

from .config import get_settings
from .db import engine, init_db
from .harness.copilot_sdk_runtime import ensure_copilot_client, get_copilot_sdk_status, stop_copilot_client
from .harness.session_cleanup import session_cleanup_loop
from .integrations.registry import get_itsm, get_observability
from .routers import admin, agents, apps, auth, chat, connectors, library, providers, skills, teams, vault
from .seed import seed

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with Session(engine) as session:
        seed(session)
    # Warm up official github-copilot-sdk CLI runtime unless disabled or running under pytest
    settings = get_settings()
    cleanup_task: asyncio.Task[None] | None = None
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        cleanup_task = asyncio.create_task(session_cleanup_loop())
        if settings.harness_engine == "copilot-sdk":
            try:
                await ensure_copilot_client()
            except Exception as exc:
                logger.warning("Copilot SDK warm-start skipped (will retry on first turn): %s", exc)
    try:
        yield
    finally:
        if cleanup_task is not None:
            cleanup_task.cancel()
            try:
                await cleanup_task
            except asyncio.CancelledError:
                pass
        await stop_copilot_client()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Optimus Enterprise Copilot API", version="0.2.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(agents.router)
    app.include_router(skills.router)
    app.include_router(teams.router)
    app.include_router(apps.router)
    app.include_router(providers.router)
    app.include_router(vault.router)
    app.include_router(connectors.router)
    app.include_router(chat.router)
    app.include_router(library.router)

    @app.get("/api/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "app": settings.app_name,
            "database": engine.dialect.name,
            "auth_mode": settings.auth_mode,
            "itsm": get_itsm().name,
            "observability": get_observability().name,
            "copilot_sdk": await get_copilot_sdk_status(ensure_started=False),
        }

    return app


app = create_app()

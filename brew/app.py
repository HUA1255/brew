"""FastAPI application factory."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI

from brew import __version__
from brew.api import api_router
from brew.auth import BearerAuthMiddleware
from brew.config import Settings
from brew.errors import register_exception_handlers
from brew.store import JobStore
from brew.worker import Worker


def create_app(
    settings: Settings,
    *,
    llm_transport=None,
    session_id: str | None = None,
) -> FastAPI:
    """Build the app; ``llm_transport`` is the test seam for the model calls."""

    resolved_session_id = session_id or ("brew-" + uuid.uuid4().hex[:12])

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = JobStore(settings.db_path)
        worker = Worker(
            store,
            settings,
            llm_transport=llm_transport,
            session_id=resolved_session_id,
        )
        app.state.store = store
        app.state.worker = worker
        worker.start()
        try:
            yield
        finally:
            worker.stop()
            store.close()

    app = FastAPI(
        title="Brew",
        version=__version__,
        docs_url=None,
        openapi_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.llm_transport = llm_transport
    app.state.llm_session_id = resolved_session_id

    register_exception_handlers(app)
    app.add_middleware(BearerAuthMiddleware, token=settings.api_token)
    app.include_router(api_router)
    return app

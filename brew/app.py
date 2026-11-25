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
from brew.xhs.client import PageRateLimiter
from brew.xhs.cookies import CookieStore


def create_app(
    settings: Settings,
    *,
    llm_transport=None,
    session_id: str | None = None,
    fetcher=None,
) -> FastAPI:
    """Build the app; ``fetcher`` is the test seam for XHS page requests."""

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
        if app.state.fetcher is None:
            from brew.xhs.fetcher import CurlCffiFetcher

            app.state.fetcher = CurlCffiFetcher(settings)
        worker.start()
        try:
            yield
        finally:
            worker.stop()
            store.close()
            close = getattr(app.state.fetcher, "aclose", None)
            if close is not None:
                await close()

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
    app.state.fetcher = fetcher
    app.state.xhs_limiter = PageRateLimiter(settings.xhs_min_interval)
    app.state.cookie_store = CookieStore(settings.cookie_file)

    register_exception_handlers(app)
    app.add_middleware(BearerAuthMiddleware, token=settings.api_token)
    app.include_router(api_router)
    return app

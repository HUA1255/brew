"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Callable

from fastapi import FastAPI

from brew import __version__
from brew.api import api_router
from brew.auth import BearerAuthMiddleware
from brew.config import Settings
from brew.errors import register_exception_handlers
from brew.http import Utf8JSONResponse
from brew.links import GraphicLinks
from brew.jobs import utc_now_datetime
from brew.retention import cleanup_once, retention_loop
from brew.store import FileStore, JobStore
from brew.worker import Worker
from brew.xhs.client import PageRateLimiter
from brew.xhs.cookies import CookieStore


def create_app(
    settings: Settings,
    *,
    llm_transport=None,
    session_id: str | None = None,
    fetcher=None,
    link_transport=None,
    search_transport=None,
    page_transport=None,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Build the app.

    ``fetcher`` is the test seam for XHS page/media requests; ``clock`` is the
    injected wall clock used by retention and file timestamps.
    """

    resolved_session_id = session_id or ("brew-" + uuid.uuid4().hex[:12])
    resolved_clock = clock or utc_now_datetime

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = JobStore(settings.db_path)
        file_store = FileStore(settings.db_path)
        if app.state.fetcher is None:
            from brew.xhs.fetcher import CurlCffiFetcher

            app.state.fetcher = CurlCffiFetcher(settings)
        worker = Worker(
            store,
            settings,
            llm_transport=llm_transport,
            search_transport=search_transport,
            page_transport=page_transport,
            session_id=resolved_session_id,
            file_store=file_store,
            fetcher=app.state.fetcher,
            links=app.state.links,
            limiter=app.state.xhs_limiter,
            cookie_store=app.state.cookie_store,
            clock=resolved_clock,
        )
        app.state.store = store
        app.state.file_store = file_store
        app.state.worker = worker

        cleanup_once(file_store, settings.retention_days, resolved_clock)
        retention_task = asyncio.create_task(
            retention_loop(
                file_store,
                settings.retention_days,
                settings.retention_interval,
                resolved_clock,
            )
        )
        worker.start()
        try:
            yield
        finally:
            retention_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await retention_task
            worker.stop()
            store.close()
            file_store.close()
            close = getattr(app.state.fetcher, "aclose", None)
            if close is not None:
                await close()

    app = FastAPI(
        title="Brew",
        version=__version__,
        docs_url=None,
        openapi_url=None,
        redoc_url=None,
        default_response_class=Utf8JSONResponse,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.links = GraphicLinks(settings, link_transport)
    app.state.llm_transport = llm_transport
    app.state.llm_session_id = resolved_session_id
    app.state.fetcher = fetcher
    app.state.clock = resolved_clock
    app.state.health_probe_cache = {}
    app.state.xhs_limiter = PageRateLimiter(settings.xhs_min_interval)
    app.state.cookie_store = CookieStore(settings.cookie_file)

    register_exception_handlers(app)
    app.add_middleware(
        BearerAuthMiddleware,
        token=settings.api_token,
        business_token=settings.business_token,
    )
    app.include_router(api_router)
    return app

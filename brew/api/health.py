"""``/v1/health``: liveness, readiness and model reachability."""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from brew import __version__
from brew.config import Settings
from brew.llm import LLMClient

router = APIRouter()

PROBE_PROMPT = "ping"
PROBE_MAX_TOKENS = 32
PROBE_TIMEOUT_SECONDS = 10.0
PROBE_CACHE_TTL = timedelta(seconds=30.0)
_PROBE_CACHE_KEY = "text_model"


class TextModelHealth(BaseModel):
    model: str
    reachable: bool


class VisionModelHealth(BaseModel):
    model: str
    configured: bool


class ModelHealth(BaseModel):
    text: TextModelHealth
    vision: VisionModelHealth


class SearchHealth(BaseModel):
    configured: bool
    provider: str


class QueueHealth(BaseModel):
    length: int
    current_job_id: str | None


class XiaohongshuHealth(BaseModel):
    cookie: Literal["absent", "guest", "uploaded"]


class HealthResponse(BaseModel):
    online: bool
    ready: bool
    version: str
    commit: str | None
    search: SearchHealth
    model: ModelHealth
    queue: QueueHealth
    xiaohongshu: XiaohongshuHealth


def _ready(store, data_dir: Path) -> bool:
    try:
        store.ping()
    except Exception:
        return False
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".health-", delete=True):
            pass
    except OSError:
        return False
    return True


async def _probe_text_model(
    settings: Settings, transport, session_id: str
) -> bool:
    timeout = min(PROBE_TIMEOUT_SECONDS, settings.http_timeout)
    client = LLMClient(
        settings.opencode_base,
        settings.opencode_api_key,
        settings.summary_model,
        transport=transport,
        timeout=timeout,
        session_id=session_id,
    )
    try:
        return await client.probe(PROBE_PROMPT, max_tokens=PROBE_MAX_TOKENS)
    except Exception:
        return False
    finally:
        await client.aclose()


async def _text_model_reachable(
    settings: Settings,
    transport,
    session_id: str,
    *,
    clock: Callable[[], datetime],
    cache: dict,
) -> bool:
    """Probe at most once per TTL; both success and failure are cached."""
    now = clock()
    cached = cache.get(_PROBE_CACHE_KEY)
    if cached is not None:
        cached_at, reachable = cached
        age = now - cached_at
        if timedelta(0) <= age < PROBE_CACHE_TTL:
            return reachable

    reachable = await _probe_text_model(settings, transport, session_id)
    cache[_PROBE_CACHE_KEY] = (now, reachable)
    return reachable


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    store = request.app.state.store
    worker = request.app.state.worker
    reachable = settings.summary_configured and await _text_model_reachable(
        settings,
        request.app.state.llm_transport,
        request.app.state.llm_session_id,
        clock=request.app.state.clock,
        cache=request.app.state.health_probe_cache,
    )
    return HealthResponse(
        online=True,
        ready=_ready(store, settings.data_dir),
        version=__version__,
        commit=settings.commit,
        search=SearchHealth(
            configured=settings.search_configured, provider=settings.search_provider
        ),
        model=ModelHealth(
            text=TextModelHealth(
                model=settings.summary_model, reachable=reachable
            ),
            vision=VisionModelHealth(
                model=settings.vision_model,
                configured=settings.vision_configured,
            ),
        ),
        queue=QueueHealth(
            length=worker.queue_length(), current_job_id=worker.current_job_id()
        ),
        xiaohongshu=XiaohongshuHealth(
            cookie=request.app.state.cookie_store.source
        ),
    )

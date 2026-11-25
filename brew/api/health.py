"""``/v1/health``: liveness, readiness and model reachability."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from brew import __version__
from brew.config import Settings
from brew.llm import LLMClient

router = APIRouter()

PROBE_PROMPT = "ping"
PROBE_TIMEOUT_SECONDS = 10.0


class TextModelHealth(BaseModel):
    model: str
    reachable: bool


class VisionModelHealth(BaseModel):
    model: str
    configured: bool


class ModelHealth(BaseModel):
    text: TextModelHealth
    vision: VisionModelHealth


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


def cookie_source(cookie_file: Path) -> str:
    """Read the cookie-store *metadata* (source) only, never its contents."""
    try:
        with cookie_file.open("r", encoding="utf-8", errors="replace") as handle:
            for _ in range(8):
                line = handle.readline()
                if not line:
                    break
                line = line.strip()
                if line.startswith("# source="):
                    value = line.split("=", 1)[1].strip()
                    if value in ("guest", "uploaded"):
                        return value
    except OSError:
        return "absent"
    return "guest"


async def _text_model_reachable(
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
        await client.complete(
            [{"role": "user", "content": PROBE_PROMPT}],
            temperature=0.0,
            max_tokens=1,
        )
    except Exception:
        return False
    finally:
        await client.aclose()
    return True


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings
    store = request.app.state.store
    worker = request.app.state.worker
    reachable = await _text_model_reachable(
        settings, request.app.state.llm_transport, request.app.state.llm_session_id
    )
    return HealthResponse(
        online=True,
        ready=_ready(store, settings.data_dir),
        version=__version__,
        commit=settings.commit,
        model=ModelHealth(
            text=TextModelHealth(
                model=settings.summary_model, reachable=reachable
            ),
            vision=VisionModelHealth(
                model=settings.vision_model,
                configured=bool(settings.vision_model.strip()),
            ),
        ),
        queue=QueueHealth(
            length=worker.queue_length(), current_job_id=worker.current_job_id()
        ),
        xiaohongshu=XiaohongshuHealth(cookie=cookie_source(settings.cookie_file)),
    )

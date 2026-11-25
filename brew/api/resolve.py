"""``POST /v1/resolve``: expand a Xiaohongshu link and return note metadata."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from brew.xhs.client import PageRateLimiter, resolve_note

router = APIRouter()


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


class ResolveCounts(BaseModel):
    liked: int
    collected: int
    commented: int
    shared: int


class ResolveResponse(BaseModel):
    platform: Literal["xiaohongshu"]
    kind: Literal["image", "video", "mixed"]
    canonical_url: str
    title: str
    author: str
    published_at: str | None
    tags: list[str]
    counts: ResolveCounts
    video_url: str | None = None


@router.post("/resolve", response_model=ResolveResponse)
async def resolve(payload: ResolveRequest, request: Request) -> ResolveResponse:
    limiter: PageRateLimiter = request.app.state.xhs_limiter
    canonical_url, note = await resolve_note(
        request.app.state.fetcher,
        limiter,
        payload.url,
        cookie_store=request.app.state.cookie_store,
    )
    return ResolveResponse(
        platform="xiaohongshu",
        kind=note.kind,
        canonical_url=canonical_url,
        title=note.title,
        author=note.author,
        published_at=note.published_at,
        tags=note.tags,
        counts=ResolveCounts(**note.counts),
        video_url=note.video_url,
    )

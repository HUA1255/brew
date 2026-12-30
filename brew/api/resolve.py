"""``POST /v1/resolve``: expand a supported link and return note metadata."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from brew.api.schemas import NoteCounts, NoteMetadata, WechatArticle, XPost
from brew.xhs.client import PageRateLimiter, resolve_note

router = APIRouter()


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str


class ResolveResponse(NoteMetadata):
    platform: Literal["xiaohongshu"]
    note_id: str


@router.post("/resolve", response_model=ResolveResponse | WechatArticle | XPost)
async def resolve(
    payload: ResolveRequest, request: Request
) -> ResolveResponse | WechatArticle | XPost:
    graphic = await request.app.state.links.resolve(payload.url)
    if graphic is not None:
        return graphic
    limiter: PageRateLimiter = request.app.state.xhs_limiter
    canonical_url, note = await resolve_note(
        request.app.state.fetcher,
        limiter,
        payload.url,
        cookie_store=request.app.state.cookie_store,
    )
    return ResolveResponse(
        platform="xiaohongshu",
        note_id=note.note_id,
        kind=note.kind,
        canonical_url=canonical_url,
        title=note.title,
        author=note.author,
        published_at=note.published_at,
        tags=note.tags,
        counts=NoteCounts(**note.counts),
        video_url=note.video_url,
    )

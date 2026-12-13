"""Shared response models for resolved links.

``POST /v1/resolve`` and the ``collect`` job result expose the same note
metadata, so both contracts build on these models.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

NoteKind = Literal["image", "video", "mixed"]


class NoteCounts(BaseModel):
    liked: int
    collected: int
    commented: int
    shared: int


class NoteMetadata(BaseModel):
    kind: NoteKind
    canonical_url: str
    title: str
    author: str
    published_at: str | None
    tags: list[str]
    counts: NoteCounts
    video_url: str | None = None


class WechatArticle(BaseModel):
    platform: Literal["wechat"] = "wechat"
    kind: Literal["article"] = "article"
    canonical_url: str
    title: str
    account: str
    author: str | None
    published_at: str | None
    text: str
    images: list[str]
    video_url: None = None

"""Shared response models for resolved links and the capability manifest.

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


class XQuote(BaseModel):
    author: str
    username: str
    text: str


class XCounts(BaseModel):
    liked: int | None
    shared: int | None
    commented: int | None
    views: int | None


class XPost(XQuote):
    platform: Literal["x"] = "x"
    kind: Literal["post", "article", "video", "mixed"]
    canonical_url: str
    title: str | None
    published_at: str | None
    images: list[str]
    video_url: str | None
    quote: XQuote | None
    counts: XCounts


class CollectionRequirement(BaseModel):
    capability: Literal["content.collect"]
    placement: Literal["same_instance"]


class SearchStage(BaseModel):
    accepts: list[str]
    produces: list[str]
    ready: bool


class Capability(BaseModel):
    id: str
    major: Literal[1]
    binding: str
    accepts: list[str]
    produces: list[str]
    execution: Literal["sync", "job"]
    data_use: list[Literal[
        "external_site", "external_text_model", "external_vision_model", "external_search"
    ]]
    ready: bool
    platforms: list[Literal["xiaohongshu", "wechat", "x"]] | None = None
    requires: list[CollectionRequirement] | None = None
    search: SearchStage | None = None


class NodeManifest(BaseModel):
    document: Literal["node.manifest"]
    protocol: Literal[1]
    instance_id: str
    product: Literal["brew"]
    product_version: str
    revision: int
    capabilities: list[Capability]

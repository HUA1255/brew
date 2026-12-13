"""Collect a graphic link or Xiaohongshu note: metadata plus waterless media downloads.

The page is fetched exactly once through the injected fetcher (sharing the
resolve pipeline and its error mapping), then every image in ``imageList``
order is downloaded. Live photos bring their short video along. Pure video
notes download no images and return only the direct ``video_url``.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from brew.links import GraphicLinks
from brew.store import FileStore
from brew.xhs.client import PageRateLimiter, resolve_note
from brew.xhs.errors import format_fetch_failure, host_path, map_fetch_error
from brew.xhs.fetcher import Fetcher, FetchNetworkError, FetchTimeout
from brew.xhs.parser import ParsedNote

DOWNLOAD_CONCURRENCY = 4

logger = logging.getLogger(__name__)

_EXTENSIONS = {
    "image/gif": ".gif",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/avif": ".avif",
    "video/mp4": ".mp4",
}


def normalize_content_type(value: str | None) -> str | None:
    if not value:
        return None
    base = value.split(";", 1)[0].strip().lower()
    return base or None


def extension_for(content_type: str | None) -> str:
    return _EXTENSIONS.get(content_type or "", ".bin")


@dataclass(frozen=True)
class MediaEntry:
    """One download slot: the image at ``imageList`` position ``index``."""

    index: int
    url: str
    live: bool


@dataclass(frozen=True)
class Downloaded:
    """A fetched media payload and the entry it belongs to."""

    entry: MediaEntry
    payload: bytes
    content_type: str | None


def media_entries(note: ParsedNote) -> list[MediaEntry]:
    """Image/live-video entries in ``imageList`` order (none for video notes)."""
    if note.kind not in {"image", "mixed"}:
        return []
    entries: list[MediaEntry] = []
    for position, image_url in enumerate(note.images):
        number = position + 1
        entries.append(MediaEntry(number, image_url, False))
        if position < len(note.live_photos):
            live_url = note.live_photos[position]
            if live_url:
                entries.append(MediaEntry(number, live_url, True))
    return entries


def filename_for(entry: MediaEntry, content_type: str | None) -> str:
    suffix = extension_for(content_type)
    stem = f"{entry.index:02d}"
    if entry.live:
        stem += "-live"
    return stem + suffix


def staging_dir(data_dir: Path, job_id: str) -> Path:
    return Path(data_dir) / "jobs" / job_id


def reset_staging(path: Path) -> None:
    """Remove a previous attempt's partial downloads (retries are idempotent)."""
    shutil.rmtree(path, ignore_errors=True)


async def _download(fetcher: Fetcher | GraphicLinks, entry: MediaEntry) -> Downloaded:
    started = time.monotonic()
    try:
        payload, content_type = await fetcher.fetch_bytes(entry.url)
    except (FetchTimeout, FetchNetworkError) as error:
        logger.warning(
            "%s",
            format_fetch_failure(
                stage="download",
                url=entry.url,
                elapsed_ms=(time.monotonic() - started) * 1000,
                error=error,
            ),
        )
        safe_url = host_path(entry.url)
        map_fetch_error(
            error,
            stage="download",
            timeout_detail=f"媒体下载超时：{safe_url}",
            network_detail=f"媒体下载失败：{safe_url}",
        )
    return Downloaded(entry, payload, content_type)


async def _download_all(
    fetcher: Fetcher | GraphicLinks, entries: list[MediaEntry]
) -> list[Downloaded]:
    semaphore = asyncio.Semaphore(DOWNLOAD_CONCURRENCY)

    async def run(entry: MediaEntry) -> Downloaded:
        async with semaphore:
            return await _download(fetcher, entry)

    outcomes = await asyncio.gather(
        *(run(entry) for entry in entries), return_exceptions=True
    )
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
    return outcomes


async def collect_note(
    fetcher: Fetcher,
    limiter: PageRateLimiter,
    raw_url: str,
    *,
    job_id: str,
    data_dir: Path,
    file_store: FileStore,
    clock: Callable[[], datetime],
    links: GraphicLinks | None = None,
    cookie_store=None,
    is_active: Callable[[], bool] | None = None,
    on_parsed: Callable[[], None] | None = None,
) -> dict:
    """Fetch one note page, download its media, and return the job result."""
    staging = staging_dir(data_dir, job_id)
    reset_staging(staging)

    graphic = await links.resolve(raw_url) if links else None
    if graphic is None:
        canonical_url, note = await resolve_note(
            fetcher, limiter, raw_url, cookie_store=cookie_store
        )
        entries = media_entries(note)
        downloader = fetcher
    else:
        entries = [MediaEntry(i, url, False) for i, url in enumerate(graphic.images, 1)]
        downloader = links
    if on_parsed is not None:
        on_parsed()

    files: list[dict] = []
    if entries:
        downloaded = await _download_all(downloader, entries)
        if is_active is not None and not is_active():
            # Cancelled while downloading: leave no rows and no orphan blobs.
            shutil.rmtree(staging, ignore_errors=True)
        else:
            created_at = clock().isoformat()
            staging.mkdir(parents=True, exist_ok=True)
            for download in downloaded:
                entry = download.entry
                payload = download.payload
                normalized = normalize_content_type(download.content_type)
                filename = filename_for(entry, normalized)
                path = staging / filename
                path.write_bytes(payload)
                record = file_store.create(
                    job_id=job_id,
                    filename=filename,
                    content_type=normalized,
                    size_bytes=len(payload),
                    sha256=hashlib.sha256(payload).hexdigest(),
                    stored_path=str(path),
                    created_at=created_at,
                )
                files.append(record.public())

    if graphic is not None:
        return {**graphic.model_dump(), "files": files}
    return {
        "note_id": note.note_id,
        "canonical_url": canonical_url,
        "kind": note.kind,
        "title": note.title,
        "desc": note.desc,
        "author": note.author,
        "author_id": note.author_id,
        "published_at": note.published_at,
        "tags": note.tags,
        "counts": note.counts,
        "video_url": note.video_url,
        "files": files,
    }

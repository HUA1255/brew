"""Select image, live-photo and video URLs from a parsed XHS note.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

Differences from upstream: tokens fall back per image, missing
``video.media.stream`` is guarded, and URL unescaping only touches
``\\uXXXX`` escapes (never the whole string).
"""

from __future__ import annotations

import re
from typing import Any

_UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")


def unescape_url(url: str) -> str:
    if not url:
        return ""
    escaped = url.replace("\\/", "/")
    return _UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), escaped)


def _first_url(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return unescape_url(value)
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item:
                return unescape_url(item)
    return None


def _token_from_url(url: Any) -> str:
    if not isinstance(url, str) or not url:
        return ""
    if "://" not in url:
        return url.split("!")[0].strip()
    parts = url.split("/")
    if len(parts) <= 5:
        return ""
    return "/".join(parts[5:]).split("!")[0]


def image_token(image: Any) -> str:
    """Return a waterless image token: fileId, else urlDefault, else urlPre."""
    if not isinstance(image, dict):
        return ""
    token = image.get("fileId")
    if not isinstance(token, str) or not token:
        token = _token_from_url(image.get("urlDefault"))
    if not token:
        token = _token_from_url(image.get("urlPre"))
    return unescape_url(token).strip().lstrip("/")


def image_urls(images: Any) -> list[str]:
    if not isinstance(images, list):
        return []
    urls: list[str] = []
    for image in images:
        token = image_token(image)
        if token:
            urls.append(f"https://sns-img-bd.xhscdn.com/{token}")
    return urls


def live_photo_urls(images: Any) -> list[str | None]:
    """Return one live-photo video URL per image (``None`` when absent)."""
    if not isinstance(images, list):
        return []
    result: list[str | None] = []
    for image in images:
        stream = image.get("stream") if isinstance(image, dict) else None
        url = None
        if isinstance(stream, dict):
            for variants in stream.values():
                items = variants if isinstance(variants, list) else [variants]
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    candidate = _first_url(item.get("backupUrls")) or _first_url(
                        item.get("masterUrl")
                    )
                    if candidate:
                        url = candidate
                        break
                if url:
                    break
        result.append(url)
    return result


def deep_get(data: Any, keys: tuple[str, ...]) -> Any:
    """Walk nested mappings; ``[-1]`` selects the last map/list value."""
    current = data
    for key in keys:
        if key == "[-1]":
            current = _last_map_value(current)
        elif isinstance(current, dict):
            current = current.get(key)
        else:
            return None
        if current is None:
            return None
    return current


def _last_map_value(container: Any) -> Any:
    if isinstance(container, dict):
        values = list(container.values())
        return values[-1] if values else None
    if isinstance(container, list):
        if not container:
            return None
        last = container[-1]
        if isinstance(last, list) and len(last) == 2:
            return last[1]
        return last
    return None


def select_video_url(video: Any) -> str | None:
    """Prefer the original ``originVideoKey``; else the highest stream."""
    origin_key = deep_get(video, ("consumer", "originVideoKey"))
    if isinstance(origin_key, str) and origin_key:
        return unescape_url(f"https://sns-video-bd.xhscdn.com/{origin_key}")

    stream = deep_get(video, ("media", "stream"))
    if not isinstance(stream, dict):
        return None

    candidates: list[tuple[float, str]] = []
    for variants in stream.values():
        items = variants if isinstance(variants, list) else [variants]
        for item in items:
            if not isinstance(item, dict):
                continue
            url = _first_url(item.get("backupUrls")) or _first_url(
                item.get("masterUrl")
            )
            if url:
                candidates.append((_to_float(item.get("height")), url))
    if not candidates:
        return None
    candidates.sort(key=lambda candidate: candidate[0])
    return candidates[-1][1]


def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default

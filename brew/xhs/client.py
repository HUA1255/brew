"""Resolve a single Xiaohongshu note through the injected fetcher.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

Differences from upstream: exactly one page request per resolve (short-link
redirects are followed inside that request and the returned HTML is reused),
a monotonic per-platform rate limiter, no internal retries, and failures are
reported as Brew API error codes.
"""

from __future__ import annotations

import asyncio
import threading
import time

from brew.errors import ApiError
from brew.xhs.fetcher import Fetcher, FetchNetworkError, FetchTimeout
from brew.xhs.parser import (
    ParsedNote,
    UnsupportedNote,
    html_looks_like_login,
    parse_note,
)
from brew.xhs.urls import InvalidLink, UnsupportedLink, is_login_url, parse_link

LOGIN_REQUIRED_DETAIL = "需要登录或通过安全验证后才能解析该笔记"


class PageRateLimiter:
    """Serialize page requests and keep a minimum gap between their starts.

    Uses a threading lock and an absolute planned-start time so the limiter
    can be shared by the HTTP event loop and the worker's per-job loops (the
    ``asyncio.run`` boundary makes an ``asyncio.Lock`` unsafe here).
    """

    def __init__(self, min_interval: float, *, clock=time.monotonic) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._lock = threading.Lock()
        self._last_started: float | None = None

    async def wait(self) -> None:
        with self._lock:
            now = self._clock()
            delay = 0.0
            if self._last_started is not None and self.min_interval > 0:
                delay = self._last_started + self.min_interval - now
                if delay < 0:
                    delay = 0.0
            self._last_started = now + delay
        if delay > 0:
            await asyncio.sleep(delay)


def _invalid(detail: str) -> ApiError:
    return ApiError(400, detail, "INVALID_URL", "resolve")


def _unsupported(detail: str) -> ApiError:
    return ApiError(400, detail, "UNSUPPORTED_URL", "resolve")


def _login_required() -> ApiError:
    return ApiError(502, LOGIN_REQUIRED_DETAIL, "VIDEO_LOGIN_REQUIRED", "resolve")


async def resolve_note(
    fetcher: Fetcher,
    limiter: PageRateLimiter,
    raw_url: str,
    *,
    cookie: str | None = None,
) -> tuple[str, ParsedNote]:
    """Fetch the note page once and return ``(canonical_url, note)``."""
    try:
        target = parse_link(raw_url)
    except InvalidLink as error:
        raise _invalid(str(error)) from error
    except UnsupportedLink as error:
        raise _unsupported(str(error)) from error

    await limiter.wait()
    try:
        response = await fetcher.fetch(target.url, cookie=cookie)
    except FetchTimeout as error:
        raise ApiError(
            504, "小红书页面请求超时", "DOWNLOAD_TIMEOUT", "resolve"
        ) from error
    except FetchNetworkError as error:
        raise ApiError(
            502, "小红书页面请求失败", "DOWNLOAD_NETWORK_ERROR", "resolve"
        ) from error

    if response.status_code >= 400:
        raise ApiError(
            502,
            f"小红书页面请求失败（HTTP {response.status_code}）",
            "DOWNLOAD_NETWORK_ERROR",
            "resolve",
        )

    canonical_url = response.url
    if is_login_url(canonical_url):
        raise _login_required()

    try:
        resolved = parse_link(canonical_url)
    except InvalidLink as error:
        raise _invalid(str(error)) from error
    except UnsupportedLink as error:
        raise _unsupported(str(error)) from error
    if resolved.kind == "short":
        raise _invalid("小红书短链未能跳转到笔记页面")

    try:
        note = parse_note(response.text)
    except UnsupportedNote as error:
        raise _unsupported(str(error)) from error
    if note is None:
        if html_looks_like_login(response.text):
            raise ApiError(
                502,
                "页面要求登录或完成安全验证",
                "VIDEO_LOGIN_REQUIRED",
                "resolve",
            )
        raise _login_required()
    return canonical_url, note

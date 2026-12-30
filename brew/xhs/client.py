"""Resolve a single Xiaohongshu note through the injected fetcher.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

Differences from upstream: at most two page requests (one retry after a
transport failure, on a fresh session), plus at most one guest-cookie
escalation round (homepage + one retry); never loops further. Short-link
redirects are followed inside the request and the returned HTML is reused, a
monotonic per-platform rate limiter spaces every request including retries,
and failures are reported as Brew API error codes.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Mapping
from urllib.parse import urlsplit

from brew.errors import ApiError
from brew.xhs.errors import format_fetch_failure, http_status_error, map_fetch_error
from brew.xhs.fetcher import Fetcher, FetchNetworkError, FetchTimeout
from brew.xhs.parser import (
    ParsedNote,
    UnsupportedNote,
    html_looks_like_login,
    parse_note,
)
from brew.xhs.urls import (
    InvalidLink,
    ParsedLink,
    UnsupportedLink,
    is_login_url,
    note_id_from_url,
    parse_link,
)

LOGIN_REQUIRED_DETAIL = "需要登录或通过安全验证后才能解析该笔记"
BLOCKED_DETAIL = "页面要求登录或完成安全验证"
XHS_HOMEPAGE = "https://www.xiaohongshu.com/"
REDNOTE_HOMEPAGE = "https://www.rednote.com/"
GUEST_COOKIE_NAMES = ("a1", "web_session")
PAGE_FETCH_ATTEMPTS = 2

logger = logging.getLogger(__name__)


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


def _login_required(detail: str = LOGIN_REQUIRED_DETAIL) -> ApiError:
    return ApiError(502, detail, "VIDEO_LOGIN_REQUIRED", "resolve")


class _Blocked(Exception):
    """The page was a login/verification wall instead of a note."""

    def __init__(self, detail: str, page_url: str, note_id: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.page_url = page_url
        self.note_id = note_id


def _homepage_for(page_url: str) -> str:
    host = (urlsplit(page_url).hostname or "").lower()
    if host == "rednote.com" or host.endswith(".rednote.com"):
        return REDNOTE_HOMEPAGE
    return XHS_HOMEPAGE


def guest_cookie_from(cookies: Mapping[str, str]) -> str | None:
    """Build the stored guest cookie header from homepage ``Set-Cookie``."""
    pairs = [
        f"{name}={value}"
        for name in GUEST_COOKIE_NAMES
        if (value := cookies.get(name))
    ]
    return "; ".join(pairs) or None


def _warn_fetch_failure(
    url: str,
    started: float,
    *,
    error: FetchTimeout | FetchNetworkError | None = None,
    http_status: int | None = None,
) -> None:
    """Log one WARNING for a failed resolve request (URL reduced to host+path)."""
    logger.warning(
        "%s",
        format_fetch_failure(
            stage="resolve",
            url=url,
            elapsed_ms=(time.monotonic() - started) * 1000,
            error=error,
            http_status=http_status,
        ),
    )


async def _fetch_once(
    fetcher: Fetcher,
    limiter: PageRateLimiter,
    target: ParsedLink,
    expected_id: str | None,
    cookie: str | None,
) -> tuple[str, ParsedNote]:
    attempts = 0
    while True:
        attempts += 1
        await limiter.wait()
        started = time.monotonic()
        try:
            response = await fetcher.fetch(target.url, cookie=cookie)
            break
        except FetchTimeout as error:
            _warn_fetch_failure(target.url, started, error=error)
            map_fetch_error(
                error,
                stage="resolve",
                timeout_detail="小红书页面请求超时",
                network_detail="小红书页面请求失败",
            )
        except FetchNetworkError as error:
            _warn_fetch_failure(target.url, started, error=error)
            if attempts >= PAGE_FETCH_ATTEMPTS:
                map_fetch_error(
                    error,
                    stage="resolve",
                    timeout_detail="小红书页面请求超时",
                    network_detail="小红书页面请求失败",
                )
            # A transport failure may come from a connection that is already
            # dead; drop the session so the retry does not reuse it.
            await fetcher.reset_session()

    if response.status_code >= 400:
        _warn_fetch_failure(
            target.url, started, http_status=response.status_code
        )
        raise http_status_error(
            response.status_code, stage="resolve", detail="小红书页面请求失败"
        )

    canonical_url = response.url
    try:
        resolved = parse_link(canonical_url)
    except (InvalidLink, UnsupportedLink) as error:
        if is_login_url(canonical_url):
            raise _Blocked(BLOCKED_DETAIL, canonical_url) from error
        if isinstance(error, InvalidLink):
            raise _invalid(str(error)) from error
        raise _unsupported(str(error)) from error

    # Login markers can appear in the query of a single-note URL.
    note_id = note_id_from_url(resolved.url) if resolved.kind == "note" else None
    if note_id is not None and expected_id not in (None, note_id):
        raise _unsupported("跳转前后的小红书笔记编号不一致")

    if is_login_url(canonical_url):
        raise _Blocked(BLOCKED_DETAIL, canonical_url, note_id)

    if note_id is None:
        raise _invalid("小红书短链未能跳转到笔记页面")

    try:
        note = parse_note(response.text, note_id)
    except UnsupportedNote as error:
        raise _unsupported(str(error)) from error
    if note is None:
        detail = (
            BLOCKED_DETAIL
            if html_looks_like_login(response.text)
            else LOGIN_REQUIRED_DETAIL
        )
        raise _Blocked(detail, canonical_url, note_id)
    return canonical_url, note


async def _acquire_guest_cookie(
    fetcher: Fetcher, limiter: PageRateLimiter, page_url: str
) -> str | None:
    """Request the matching homepage and return its ``a1``/``web_session``."""
    homepage = _homepage_for(page_url)
    await limiter.wait()
    started = time.monotonic()
    try:
        response = await fetcher.fetch(homepage)
    except (FetchTimeout, FetchNetworkError) as error:
        _warn_fetch_failure(homepage, started, error=error)
        map_fetch_error(
            error,
            stage="resolve",
            timeout_detail="小红书首页请求超时",
            network_detail="小红书首页请求失败",
        )
    if response.status_code >= 400:
        _warn_fetch_failure(homepage, started, http_status=response.status_code)
        raise http_status_error(
            response.status_code, stage="resolve", detail="小红书首页请求失败"
        )
    return guest_cookie_from(response.cookies)


async def resolve_note(
    fetcher: Fetcher,
    limiter: PageRateLimiter,
    raw_url: str,
    *,
    cookie: str | None = None,
    cookie_store=None,
) -> tuple[str, ParsedNote]:
    """Fetch the note, upgrading once to a guest cookie when blocked.

    The cookie file is read (and hot-reloaded) for every request. An
    ``uploaded`` cookie is retried as-is and never replaced; ``guest`` or
    ``absent`` state allows exactly one homepage visit and one retry.
    """
    try:
        target = parse_link(raw_url)
    except InvalidLink as error:
        raise _invalid(str(error)) from error
    except UnsupportedLink as error:
        raise _unsupported(str(error)) from error

    stored = cookie_store.read() if cookie_store is not None else None
    current_cookie = stored.cookie if stored is not None else cookie

    expected_id = note_id_from_url(target.url) if target.kind == "note" else None
    try:
        return await _fetch_once(fetcher, limiter, target, expected_id, current_cookie)
    except _Blocked as blocked:
        if cookie_store is None or (
            stored is not None and stored.source == "uploaded"
        ):
            raise _login_required(blocked.detail) from blocked

        guest = await _acquire_guest_cookie(fetcher, limiter, blocked.page_url)
        if guest is None:
            raise _login_required(blocked.detail) from blocked
        effective = cookie_store.save_guest(guest)
        try:
            return await _fetch_once(
                fetcher, limiter, target, expected_id or blocked.note_id, effective.cookie
            )
        except _Blocked as again:
            raise _login_required(again.detail) from again

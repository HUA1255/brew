"""XHS page fetcher: a thin protocol plus the real curl_cffi implementation.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

The protocol keeps the network boundary injectable: tests pass an offline
fake, while production builds :class:`CurlCffiFetcher` lazily. ``curl_cffi``
is imported only inside the real implementation, never on the test path.
"""

from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass
from typing import Mapping, Protocol
from urllib.parse import urlsplit

ACCEPT_HEADER = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,"
    "image/avif,image/webp,image/apng,*/*;q=0.8,"
    "application/signed-exchange;v=b3;q=0.7"
)
ACCEPT_LANGUAGE_HEADER = "zh-CN,zh;q=0.9,en;q=0.8,en-GB;q=0.7,en-US;q=0.6"


@dataclass(frozen=True)
class FetchResponse:
    """One fetched page, already following redirects."""

    url: str
    status_code: int
    text: str
    cookies: Mapping[str, str]
    content_type: str | None = None


class FetchTimeout(Exception):
    """The upstream page did not answer within the configured timeout."""


class FetchNetworkError(Exception):
    """A transport-level failure (DNS, TLS, connection, bad status...)."""


class Fetcher(Protocol):
    async def fetch(self, url: str, *, cookie: str | None = None) -> FetchResponse:
        """Fetch an HTML page, following redirects."""

    async def fetch_bytes(
        self, url: str, *, cookie: str | None = None
    ) -> tuple[bytes, str | None]:
        """Fetch raw bytes (media downloads in a later ticket)."""


def cookie_header_to_dict(cookie: str | None) -> dict[str, str]:
    """Parse a ``name=value; name=value`` cookie header into a mapping."""
    if not cookie:
        return {}
    result: dict[str, str] = {}
    for part in cookie.split(";"):
        name, separator, value = part.partition("=")
        name = name.strip()
        if separator and name:
            result[name] = value.strip()
    return result


def referer_for(url: str) -> str:
    """Return the site referer the page request should carry."""
    host = (urlsplit(url).hostname or "").lower()
    if host.endswith("rednote.com"):
        return "https://www.rednote.com/"
    return "https://www.xiaohongshu.com/"


def _headers_for(url: str) -> dict[str, str]:
    return {
        "accept": ACCEPT_HEADER,
        "accept-language": ACCEPT_LANGUAGE_HEADER,
        "referer": referer_for(url),
    }


def resolve_impersonation_profile() -> str:
    """Pick the newest supported desktop Chrome profile, else the alias."""
    from typing import get_args

    from curl_cffi.requests import BrowserTypeLiteral

    versions: list[int] = []
    for name in get_args(BrowserTypeLiteral):
        match = re.fullmatch(r"chrome(\d+)", name)
        if match:
            versions.append(int(match.group(1)))
    if versions:
        return f"chrome{max(versions)}"
    return "chrome"


class CurlCffiFetcher:
    """Real fetcher with a Chrome TLS fingerprint and disabled TLS verify.

    The session is created on first use inside the running event loop; no
    synchronous ``curl_cffi`` call is ever made from an async path.
    """

    def __init__(self, settings) -> None:
        self._settings = settings
        self._session = None
        self._session_loop = None
        self._session_guard = threading.Lock()
        self._impersonate = resolve_impersonation_profile()

    def _get_session(self):
        """Return a session bound to the current event loop.

        ``/v1/resolve`` runs on uvicorn's loop while each worker job uses its
        own ``asyncio.run`` loop, so a single shared session cannot be reused
        across both: curl_cffi raises "attached to a different loop". Keep one
        session per loop and replace it when the loop changes.
        """
        loop = asyncio.get_running_loop()
        if self._session is not None and self._session_loop is loop:
            return self._session
        with self._session_guard:
            if self._session is None or self._session_loop is not loop:
                from curl_cffi.requests import AsyncSession

                self._session = AsyncSession(
                    timeout=self._settings.http_timeout,
                    verify=False,
                    allow_redirects=True,
                    impersonate=self._impersonate,
                )
                self._session_loop = loop
        return self._session

    async def _request(self, url: str, cookie: str | None):
        from curl_cffi.requests.exceptions import RequestException, Timeout

        session = self._get_session()
        kwargs = {
            "headers": _headers_for(url),
            "timeout": self._settings.http_timeout,
            "verify": False,
            "allow_redirects": True,
            # Cookies are supplied explicitly per request; never persist the
            # homepage's Set-Cookie into the shared session jar.
            "discard_cookies": True,
        }
        cookies = cookie_header_to_dict(cookie)
        if cookies:
            kwargs["cookies"] = cookies
        try:
            return await session.get(url, **kwargs)
        except Timeout as exc:
            raise FetchTimeout(f"页面请求超时：{url}") from exc
        except RequestException as exc:
            raise FetchNetworkError(f"页面请求失败：{url}") from exc

    async def fetch(self, url: str, *, cookie: str | None = None) -> FetchResponse:
        response = await self._request(url, cookie)
        try:
            # curl_cffi fills ``response.cookies`` from this response's
            # ``Set-Cookie`` headers (not from the session jar). Anonymous
            # homepage requests use it to learn ``a1`` / ``web_session``.
            cookies = response.cookies.get_dict()
        except Exception:
            cookies = {}
        return FetchResponse(
            url=str(response.url),
            status_code=response.status_code,
            text=response.text,
            cookies=cookies,
            content_type=response.headers.get("content-type"),
        )

    async def fetch_bytes(
        self, url: str, *, cookie: str | None = None
    ) -> tuple[bytes, str | None]:
        response = await self._request(url, cookie)
        if response.status_code >= 400:
            raise FetchNetworkError(f"媒体请求失败（HTTP {response.status_code}）")
        return response.content, response.headers.get("content-type")

    async def aclose(self) -> None:
        session, self._session, self._session_loop = (
            self._session,
            None,
            None,
        )
        if session is not None:
            await session.close()

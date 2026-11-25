"""XHS link recognition and normalization.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

Differences from upstream: ``rednote.com/explore`` and ``rednote.com`` note
links are accepted, the ``www.`` prefix is optional, the full query string
(including ``xsec_token``) is preserved, and non-note pages raise an explicit
``UnsupportedLink`` instead of being silently ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

SHORT_HOSTS = frozenset({"xhslink.com", "xhslink.cn"})
NOTE_HOSTS = frozenset({"xiaohongshu.com", "rednote.com"})
LOGIN_URL_MARKERS = (
    "/login",
    "/website-login",
    "/captcha",
    "/verify",
    "redirectpath=",
)


class InvalidLink(ValueError):
    """The input is not a well-formed Xiaohongshu URL."""


class UnsupportedLink(ValueError):
    """The input is a Xiaohongshu URL, but not a single-note URL."""


@dataclass(frozen=True)
class ParsedLink:
    kind: Literal["short", "note"]
    url: str
    host: str


def _split(value: str):
    text = value.strip()
    if not text or any(character.isspace() for character in text):
        raise InvalidLink("小红书链接格式无效")
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"}:
        raise InvalidLink("小红书链接必须以 http/https 开头")
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[len("www.") :]
    if not host:
        raise InvalidLink("小红书链接缺少域名")
    return parts, host


def _normalize(parts) -> str:
    path = parts.path or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc, path, parts.query, ""))


def parse_link(value: str) -> ParsedLink:
    """Classify a user-supplied XHS URL.

    ``short`` means ``xhslink.com``/``xhslink.cn`` and must be resolved with a
    redirect-following request. ``note`` is a single-note URL whose query
    string is preserved verbatim.
    """
    parts, host = _split(value)
    normalized = _normalize(parts)

    if host in SHORT_HOSTS:
        if not [segment for segment in parts.path.split("/") if segment]:
            raise InvalidLink("小红书短链缺少路径")
        return ParsedLink("short", normalized, host)

    if host not in NOTE_HOSTS:
        raise InvalidLink("不是小红书链接")

    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) == 2 and segments[0] == "explore":
        return ParsedLink("note", normalized, host)
    if len(segments) == 3 and segments[0] == "discovery" and segments[1] == "item":
        return ParsedLink("note", normalized, host)
    if (
        len(segments) == 4
        and segments[0] == "user"
        and segments[1] == "profile"
    ):
        return ParsedLink("note", normalized, host)

    raise UnsupportedLink("链接不是单条小红书笔记（主页、合集、搜索等暂不支持）")


def note_id_from_url(value: str) -> str:
    """Return the last path segment (the note id) of a note URL."""
    segments = [segment for segment in urlsplit(value).path.split("/") if segment]
    return segments[-1] if segments else ""


def is_login_url(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in LOGIN_URL_MARKERS)

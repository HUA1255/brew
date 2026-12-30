"""Parse ``window.__INITIAL_STATE__`` and map note fields.

Derived from XHS-Downloader (https://github.com/JoeanAmier/XHS-Downloader)
Copyright (C) JoeanAmier and contributors.
Licensed under the GNU General Public License v3.0.
Upstream commit: e4fc8a61630bbe59c5002e1461302ff90eb1172b
Modified for Brew; see THIRD_PARTY_NOTICES.md.

Differences from upstream: non-empty ``new Set([...])`` / ``new Map([...])``
literals are removed with a small string/bracket-aware scanner, ``undefined``
/ ``NaN`` / ``Infinity`` and trailing commas are tolerated, unparsable state
becomes "no usable state" instead of raising, missing ``video.media.stream``
is guarded, and counts never turn a real ``0`` into ``-1``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from lxml.etree import HTML, ParserError

from brew.xhs.media import (
    deep_get,
    image_urls,
    live_photo_urls,
    select_video_url,
)

__all__ = [
    "ParsedNote",
    "UnsupportedNote",
    "clean_initial_state",
    "extract_initial_state",
    "html_looks_like_login",
    "parse_note",
]

INITIAL_STATE = "//script/text()"

_PREFIX = re.compile(r"^\s*window\.__INITIAL_STATE__\s*=\s*")
_COLLECTION = re.compile(r"new\s+(?:Set|Map)\s*\(")
_UNDEFINED = re.compile(r"(?<=[:,\[])\s*undefined\b")
_NON_FINITE = re.compile(r"(?<=[:,\[])\s*(?:NaN|[+-]?Infinity)\b")

_LOGIN_TITLE_MARKERS = (
    "安全验证",
    "请登录",
    "登录",
    "验证码",
    "滑块",
    "captcha",
    "verify",
)


class UnsupportedNote(ValueError):
    """The page held a note, but its type/media layout is not supported."""


@dataclass(frozen=True)
class ParsedNote:
    note_id: str
    kind: str  # "image" | "video" | "mixed"
    title: str
    desc: str
    author: str
    author_id: str
    published_at: str | None
    tags: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    images: list[str] = field(default_factory=list)
    live_photos: list[str | None] = field(default_factory=list)
    cover: str | None = None
    video_url: str | None = None


# ---------------------------------------------------------------------------
# __INITIAL_STATE__ extraction / cleaning
# ---------------------------------------------------------------------------


def _scan_string_end(text: str, start: int) -> int:
    """Return the index just past the JSON string starting at ``start``."""
    index = start + 1
    while index < len(text):
        character = text[index]
        if character == "\\":
            index += 2
            continue
        if character == '"':
            return index + 1
        index += 1
    return len(text)


def _scan_balanced_paren(text: str, start: int) -> int:
    """Return the index of the ``)`` matching the ``(`` at ``start``."""
    depth = 0
    index = start
    while index < len(text):
        character = text[index]
        if character == '"':
            index = _scan_string_end(text, index)
            continue
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _walk_outside_strings(text: str, transform) -> str:
    """Copy string literals verbatim; let ``transform`` rewrite other spans.

    ``transform(text, index)`` returns ``(next_index, replacement)``;
    ``replacement=None`` keeps ``text[index:next_index]`` unchanged.
    """
    output: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if character == '"':
            end = _scan_string_end(text, index)
            output.append(text[index:end])
            index = end
            continue
        end, replacement = transform(text, index)
        output.append(text[index:end] if replacement is None else replacement)
        index = end
    return "".join(output)


def _collection_step(text: str, index: int) -> tuple[int, str | None]:
    match = _COLLECTION.match(text, index)
    if match and (
        index == 0 or not (text[index - 1].isalnum() or text[index - 1] in "_$")
    ):
        open_paren = match.end() - 1
        close_paren = _scan_balanced_paren(text, open_paren)
        if close_paren != -1:
            inner = text[open_paren + 1 : close_paren].strip()
            if inner.startswith("[") and inner.endswith("]"):
                return close_paren + 1, _replace_collections(inner)
    return index + 1, None


def _replace_collections(text: str) -> str:
    """Strip ``new Set(...)`` / ``new Map(...)`` wrappers, keeping the array.

    A character scanner (rather than a backtracking regex) keeps strings and
    nested brackets intact, so a ``]`` inside a description cannot truncate
    the state.
    """
    return _walk_outside_strings(text, _collection_step)


def _trailing_comma_step(text: str, index: int) -> tuple[int, str | None]:
    if text[index] == ",":
        lookahead = index + 1
        while lookahead < len(text) and text[lookahead] in " \t\r\n":
            lookahead += 1
        if lookahead < len(text) and text[lookahead] in "]}":
            return index + 1, ""
    return index + 1, None


def _strip_trailing_commas(text: str) -> str:
    return _walk_outside_strings(text, _trailing_comma_step)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise UnsupportedNote("小红书页面状态包含重复字段")
    return obj


def clean_initial_state(text: str) -> dict:
    """Turn the JavaScript state assignment into a JSON object."""
    if not text:
        return {}
    cleaned = _PREFIX.sub("", text, count=1).strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if not cleaned:
        return {}
    cleaned = _replace_collections(cleaned)
    cleaned = _strip_trailing_commas(cleaned)
    cleaned = _UNDEFINED.sub("null", cleaned)
    cleaned = _NON_FINITE.sub("null", cleaned)
    try:
        data = json.loads(cleaned, strict=False, object_pairs_hook=_unique_object)
    except UnsupportedNote:
        raise
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _initial_states(html: str) -> list[dict]:
    if not html:
        return []
    try:
        tree = HTML(html)
        scripts = tree.xpath(INITIAL_STATE)
    except (ParserError, ValueError):
        return []
    return [clean_initial_state(script) for script in scripts if _PREFIX.match(script)]


def extract_initial_state(html: str) -> dict:
    """Require one unambiguous inline state (empty on parse failure)."""
    states = _initial_states(html)
    if len(states) > 1:
        raise UnsupportedNote("小红书页面包含多份初始状态")
    return states[0] if states else {}


def html_looks_like_login(html: str) -> bool:
    """Check the document title for login / verification markers."""
    match = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.I | re.S)
    if not match:
        return False
    title = match.group(1).lower()
    return any(marker in title for marker in _LOGIN_TITLE_MARKERS)


# ---------------------------------------------------------------------------
# Note extraction and field mapping
# ---------------------------------------------------------------------------


def _note_entries(mobile, details):
    if isinstance(mobile, dict):
        yield None, mobile

    if isinstance(details, dict):
        yield from details.items()
    elif isinstance(details, list):
        for entry in details:
            if isinstance(entry, list) and len(entry) == 2:
                yield entry[0], entry[1]
            elif isinstance(entry, dict):
                yield None, entry


def _note_from_states(states: list[dict], note_id: str | None) -> dict | None:
    matches = []
    has_notes = False
    for state in states:
        mobile = deep_get(state, ("noteData", "data", "noteData"))
        details = deep_get(state, ("note", "noteDetailMap"))
        if mobile is None and details is None:
            continue
        has_notes = True
        for key, entry in _note_entries(mobile, details):
            note = entry.get("note", entry) if isinstance(entry, dict) else None
            actual = _text(note.get("noteId")) if isinstance(note, dict) else ""
            if note_id is not None and note_id not in (key, actual):
                continue
            if not actual.strip() or (key is not None and key != actual):
                raise UnsupportedNote("小红书笔记编号缺失或冲突")
            matches.append(note)
    if not has_notes:
        return None
    if len(matches) != 1:
        raise UnsupportedNote("无法唯一确认目标小红书笔记")
    return matches[0]


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _first_text(*values: Any) -> str:
    for value in values:
        if isinstance(value, str) and value:
            return value
    return ""


def _to_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _published_at(value: Any) -> str | None:
    milliseconds = _to_int(value, -1)
    if milliseconds <= 0:
        return None
    try:
        moment = datetime.fromtimestamp(milliseconds / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.isoformat()


def _note_kind(note: dict) -> str:
    note_type = note.get("type")
    images = note.get("imageList")
    if not isinstance(images, list):
        images = []
    if note_type == "normal" and images:
        return "image"
    if note_type == "video" and images:
        return "video" if len(images) == 1 else "mixed"
    raise UnsupportedNote("无法识别的小红书笔记类型")


def _extract_tags(note: dict) -> list[str]:
    raw_tags = note.get("tagList")
    if not isinstance(raw_tags, list):
        return []
    tags: list[str] = []
    for tag in raw_tags:
        name = tag.get("name") if isinstance(tag, dict) else tag
        if isinstance(name, str) and name:
            tags.append(name)
    return tags


def _extract_counts(note: dict) -> dict[str, int]:
    interact = note.get("interactInfo")
    if not isinstance(interact, dict):
        interact = {}
    return {
        "liked": _to_int(interact.get("likedCount")),
        "collected": _to_int(interact.get("collectedCount")),
        "commented": _to_int(interact.get("commentCount")),
        "shared": _to_int(interact.get("shareCount")),
    }


def parse_note(html: str, note_id: str | None = None) -> ParsedNote | None:
    """Return the note from ``html``; ``None`` means login/verification page."""
    note = _note_from_states(_initial_states(html), note_id)
    if note is None:
        return None

    kind = _note_kind(note)
    raw_images = note.get("imageList")
    image_links = image_urls(raw_images)
    live_links = live_photo_urls(raw_images)

    if kind in {"video", "mixed"}:
        cover = image_links[0] if image_links else None
        images = image_links[1:]
        live_photos = live_links[1:]
    else:
        cover = None
        images = image_links
        live_photos = live_links

    user = note.get("user")
    if not isinstance(user, dict):
        user = {}

    return ParsedNote(
        note_id=_text(note.get("noteId")),
        kind=kind,
        title=_text(note.get("title")),
        desc=_text(note.get("desc")),
        author=_first_text(user.get("nickname"), user.get("nickName")),
        author_id=_text(user.get("userId")),
        published_at=_published_at(note.get("time")),
        tags=_extract_tags(note),
        counts=_extract_counts(note),
        images=images,
        live_photos=live_photos,
        cover=cover,
        video_url=select_video_url(note.get("video")),
    )

"""Optional per-job restrictions on external destinations."""

import re
from ipaddress import ip_address

from starlette.datastructures import Headers

from brew.config import Settings
from brew.errors import ApiError

SUMMARY = "X-Brew-Summary-Model"
VISION = "X-Brew-Vision-Model"
SEARCH = "X-Brew-Search-Provider"
IDENTIFIER = r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}"


def _safe_name(value: str, settings: Settings) -> bool:
    if not re.fullmatch(IDENTIFIER, value) or "://" in value:
        return False
    for part in {value, *re.split(r"[/:]", value)}:
        if settings.is_sensitive_value(part) or part.lower().startswith(
            ("sk-", "tvly-", "ghp_", "github_pat_")
        ):
            return False
    # A numeric tag in the first segment is indistinguishable from a port.
    # Tags after a namespace slash (Org/A:3.0_v1) remain model identifiers.
    host, colon, tag = value.partition("/")[0].partition(":")
    if host.endswith(".") or (colon and (not tag or tag.isdigit() or ":" in tag)):
        return False
    try:
        ip_address(host)
    except ValueError:
        return not re.fullmatch(
            r"localhost|.+\.(?:[a-z]{2,}|xn--[a-z0-9-]+)", host, re.IGNORECASE
        )
    return False


def advertised(settings: Settings) -> dict[str, str]:
    headers = {}
    if settings.opencode_base.rstrip("/") == "https://opencode.ai":
        if settings.summary_configured and _safe_name(settings.summary_model, settings):
            headers[SUMMARY] = settings.summary_model
        if settings.vision_configured and _safe_name(settings.vision_model, settings):
            headers[VISION] = settings.vision_model
    if settings.search_configured:
        headers[SEARCH] = settings.search_provider
    return headers


REQUIRED = {
    "summary": {SUMMARY},
    "read_images": {VISION},
    "essay": {SUMMARY, SEARCH},
}
NAMES = {name.lower(): name for name in (SUMMARY, VISION, SEARCH)}


def _mismatch() -> ApiError:
    return ApiError(412, "模型或搜索提供方不符合要求", "DESTINATION_MISMATCH", "job")


def conditions(headers: Headers) -> dict[str, str] | None:
    pins = {}
    for key, value in headers.items():
        name = NAMES.get(key.lower())
        if name is None:
            continue
        if name in pins or not re.fullmatch(IDENTIFIER, value):
            raise _mismatch()
        pins[name] = value
    return pins or None


def require_match(settings: Settings, kind: str, pins: dict[str, str] | None) -> None:
    if pins is None:
        return
    current = advertised(settings)
    if pins.keys() != REQUIRED.get(kind) or any(
        current.get(name) != value for name, value in pins.items()
    ):
        raise _mismatch()


HEADER_SCHEMAS = {
    name: {
        "description": description,
        "schema": {"type": "string", "pattern": f"^{IDENTIFIER}$"},
    }
    for name, description in (
        (SUMMARY, "OpenCode Go 文本模型，适用于 summary 和 essay。"),
        (VISION, "OpenCode Go 视觉模型，适用于 read_images。"),
        (SEARCH, "搜索提供方，essay 必须同时指定文本模型。"),
    )
}

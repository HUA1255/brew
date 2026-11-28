"""HTTP response classes shared by every route and error handler.

Starlette's ``JSONResponse`` emits a bare ``application/json`` media type. The
body is UTF-8, but Windows PowerShell 5.1 (``Invoke-RestMethod``) falls back to
ISO-8859-1 when no charset is declared, so Chinese ``title``/``desc`` fields
arrive mangled. Every JSON response therefore declares ``charset=utf-8``.

``media_type`` stays ``application/json`` on purpose: FastAPI derives the
OpenAPI media type from the response class, and the public contract must not
change.
"""

from __future__ import annotations

from typing import Any, Mapping

from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

JSON_MEDIA_TYPE = "application/json"
JSON_CONTENT_TYPE = f"{JSON_MEDIA_TYPE}; charset=utf-8"


class Utf8JSONResponse(JSONResponse):
    """A ``JSONResponse`` whose header declares UTF-8.

    The charset is added to the emitted header after construction rather than
    through ``media_type``, so OpenAPI keeps advertising ``application/json``.
    """

    media_type = JSON_MEDIA_TYPE

    def __init__(
        self,
        content: Any,
        status_code: int = 200,
        headers: Mapping[str, str] | None = None,
        media_type: str | None = None,
        background: BackgroundTask | None = None,
    ) -> None:
        super().__init__(
            content,
            status_code=status_code,
            headers=headers,
            media_type=media_type,
            background=background,
        )
        self.headers["content-type"] = JSON_CONTENT_TYPE

"""Bearer-token authentication middleware.

Auth runs for every route (including ``/v1/health``) and before request-body
validation. Query-string tokens are rejected outright.
"""

from __future__ import annotations

import secrets
from urllib.parse import parse_qsl

from brew.http import Utf8JSONResponse

AUTH_REQUIRED_DETAIL = "Authorization: Bearer <TOKEN> is required"
AUTH_INVALID_DETAIL = "The supplied Bearer token is invalid"
AUTH_QUERY_REJECTED_DETAIL = (
    "Query-string tokens are not accepted; send Authorization: Bearer instead"
)

_QUERY_TOKEN_KEYS = frozenset({"api_token", "token"})


def _unauthorized(detail: str, error_code: str) -> Utf8JSONResponse:
    return Utf8JSONResponse(
        status_code=401,
        content={"detail": detail, "error_code": error_code, "stage": "auth"},
        headers={"WWW-Authenticate": "Bearer"},
    )


def _header(scope, name: bytes) -> bytes | None:
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value
    return None


class BearerAuthMiddleware:
    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        query = parse_qsl(
            scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True
        )
        if any(key in _QUERY_TOKEN_KEYS for key, _ in query):
            response = _unauthorized(AUTH_QUERY_REJECTED_DETAIL, "AUTH_QUERY_TOKEN_REJECTED")
            await response(scope, receive, send)
            return

        raw = _header(scope, b"authorization")
        if raw is None:
            response = _unauthorized(AUTH_REQUIRED_DETAIL, "AUTH_REQUIRED")
            await response(scope, receive, send)
            return

        header = raw.decode("latin-1")
        if not header.startswith("Bearer "):
            response = _unauthorized(AUTH_INVALID_DETAIL, "AUTH_INVALID_TOKEN")
            await response(scope, receive, send)
            return

        supplied = header[len("Bearer ") :]
        if not supplied or not secrets.compare_digest(supplied, self.token):
            response = _unauthorized(AUTH_INVALID_DETAIL, "AUTH_INVALID_TOKEN")
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)

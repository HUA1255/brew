"""Bearer-token authentication middleware.

Auth runs for every route (including ``/v1/health``) and before request-body
validation. Query-string tokens are rejected outright.
"""

from __future__ import annotations

import secrets
from urllib.parse import parse_qsl

from starlette.routing import compile_path

from brew.config import Settings
from brew.errors import ErrorResponse, error_response
from brew.http import Utf8JSONResponse

AUTH_REQUIRED_DETAIL = "Authorization: Bearer <TOKEN> is required"
AUTH_INVALID_DETAIL = "The supplied Bearer token is invalid"
AUTH_QUERY_REJECTED_DETAIL = (
    "Query-string tokens are not accepted; send Authorization: Bearer instead"
)

ADMIN_RESPONSES = {
    403: {
        "model": ErrorResponse,
        "description": "Administrative access required (AUTH_FORBIDDEN).",
    }
}

_QUERY_TOKEN_KEYS = frozenset(
    {"api_token", "token", "access_token", "admin_token", "business_token"}
)


def _unauthorized(detail: str, error_code: str) -> Utf8JSONResponse:
    return Utf8JSONResponse(
        status_code=401,
        content={"detail": detail, "error_code": error_code, "stage": "auth"},
        headers={"WWW-Authenticate": "Bearer"},
    )


class BearerAuthMiddleware:
    def __init__(self, app, settings: Settings):
        self.app = app
        self.settings = settings
        self.token = settings.api_token
        self.business_token = settings.business_token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        query = parse_qsl(
            scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True
        )
        if any(key.lower() in _QUERY_TOKEN_KEYS for key, _ in query):
            response = _unauthorized(AUTH_QUERY_REJECTED_DETAIL, "AUTH_QUERY_TOKEN_REJECTED")
            await response(scope, receive, send)
            return

        values = [
            value for key, value in scope.get("headers", [])
            if key.lower() == b"authorization"
        ]
        if not values and self.settings.allows_source(scope.get("client")):
            await self._business(scope, receive, send)
            return
        if not values:
            response = _unauthorized(AUTH_REQUIRED_DETAIL, "AUTH_REQUIRED")
            await response(scope, receive, send)
            return

        header = values[0]
        if len(values) != 1 or not header.isascii() or not header.startswith(b"Bearer "):
            response = _unauthorized(AUTH_INVALID_DETAIL, "AUTH_INVALID_TOKEN")
            await response(scope, receive, send)
            return

        supplied = header[len(b"Bearer ") :].decode("ascii")
        if (
            supplied and self.token.isascii()
            and secrets.compare_digest(supplied, self.token)
        ):
            await self.app(scope, receive, send)
            return

        if not self.business_token or not secrets.compare_digest(
            supplied, self.business_token
        ):
            response = _unauthorized(AUTH_INVALID_DETAIL, "AUTH_INVALID_TOKEN")
            await response(scope, receive, send)
            return

        if self.settings.access_mode != "token" and not self.settings.allows_source(scope.get("client")):
            response = error_response(
                403, "Business access requires an approved source", "AUTH_FORBIDDEN", "auth"
            )
            await response(scope, receive, send)
            return

        await self._business(scope, receive, send)

    async def _business(self, scope, receive, send):
        if not _business_allowed(scope):
            response = error_response(
                403, "Administrative access required", "AUTH_FORBIDDEN", "auth"
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


# Only these exact method and path combinations can use limited credentials.
_BUSINESS = (
    ("GET", "/v1/health"),
    ("GET", "/v1/capabilities"),
    ("POST", "/v1/resolve"),
    ("POST", "/v1/jobs"),
    ("GET", "/v1/jobs"),
    ("GET", "/v1/jobs/{job_id}"),
    ("GET", "/v1/jobs/{job_id}/result"),
    ("POST", "/v1/jobs/{job_id}/retry"),
)
_FILE_READ = (
    ("GET", "/v1/jobs/{job_id}/files"),
    ("GET", "/v1/jobs/{job_id}/files/{file_id}/content"),
)
_ALLOWED = [(verb, compile_path(path)[0]) for verb, path in _BUSINESS + _FILE_READ]


def _business_allowed(scope) -> bool:
    return any(
        scope["method"] == verb and path.fullmatch(scope["path"])
        for verb, path in _ALLOWED
    )

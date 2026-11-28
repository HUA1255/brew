"""API errors and exception handlers.

Every error response has exactly three fields: ``detail``, ``error_code``,
``stage``.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from brew.http import Utf8JSONResponse

logger = logging.getLogger("brew.errors")


class ApiError(Exception):
    def __init__(self, status_code: int, detail: str, error_code: str, stage: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.error_code = error_code
        self.stage = stage


class ErrorResponse(BaseModel):
    detail: str
    error_code: str
    stage: str


def error_response(
    status_code: int,
    detail: str,
    error_code: str,
    stage: str,
    *,
    headers: dict[str, str] | None = None,
) -> Utf8JSONResponse:
    return Utf8JSONResponse(
        status_code=status_code,
        content={"detail": detail, "error_code": error_code, "stage": stage},
        headers=headers,
    )


async def api_error_handler(request: Request, exc: ApiError) -> Utf8JSONResponse:
    return error_response(exc.status_code, exc.detail, exc.error_code, exc.stage)


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> Utf8JSONResponse:
    errors = exc.errors()
    for error in errors:
        location = error.get("loc", ())
        if error.get("type") == "union_tag_invalid":
            context = error.get("ctx") or {}
            tag = context.get("tag")
            return error_response(
                400,
                f"不支持的任务类型：{tag}",
                "UNSUPPORTED_KIND",
                "job",
            )
        if (
            error.get("type") == "literal_error"
            and len(location) == 2
            and location[0] == "body"
            and location[1] == "kind"
        ):
            return error_response(
                400,
                f"不支持的任务类型：{error.get('input')}",
                "UNSUPPORTED_KIND",
                "job",
            )
    first = errors[0] if errors else {}
    location = ".".join(str(part) for part in first.get("loc", ())) or "body"
    message = str(first.get("msg", "Invalid request"))
    return error_response(
        422,
        f"{location}: {message}",
        "INVALID_REQUEST",
        "validation",
    )


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> Utf8JSONResponse:
    status = exc.status_code
    if status == 404:
        return error_response(404, "接口不存在", "NOT_FOUND", "routing")
    if status == 405:
        return error_response(405, "请求方法不被允许", "METHOD_NOT_ALLOWED", "routing")
    if status == 400 and exc.detail == "There was an error parsing the body":
        return error_response(
            422,
            "body: 无法解析请求体（需要 UTF-8 JSON）",
            "INVALID_REQUEST",
            "validation",
        )
    if status >= 500:
        return error_response(500, "服务器内部错误", "INTERNAL_ERROR", "server")
    detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
    return error_response(status, detail, "INVALID_REQUEST", "routing")


async def internal_error_handler(request: Request, exc: Exception) -> Utf8JSONResponse:
    logger.error(
        "unhandled error on %s %s",
        request.method,
        request.url.path,
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    return error_response(500, "服务器内部错误", "INTERNAL_ERROR", "server")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, internal_error_handler)

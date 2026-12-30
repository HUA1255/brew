"""``PUT /v1/xiaohongshu/cookies``: write-only manual cookie upload.

The endpoint accepts a raw browser cookie header and replaces the stored
cookie with ``source=uploaded``. There is deliberately no read endpoint: the
contents are only ever sent upstream to Xiaohongshu. ``/v1/health`` reports
the source (``absent`` / ``guest`` / ``uploaded``) and nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from brew.auth import ADMIN_RESPONSES
from brew.xhs.cookies import MAX_COOKIE_BYTES

router = APIRouter()


class CookieUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cookie: str = Field(min_length=1)

    @field_validator("cookie")
    @classmethod
    def _validate_cookie(cls, value: str) -> str:
        cookie = value.strip()
        if not cookie:
            raise ValueError("cookie 不能为空")
        if any(character in cookie for character in ("\r", "\n", "\x00")):
            raise ValueError("cookie 不能包含控制字符")
        if len(cookie.encode("utf-8")) > MAX_COOKIE_BYTES:
            raise ValueError(f"cookie 不能超过 {MAX_COOKIE_BYTES} 字节")
        return cookie


@router.put("/xiaohongshu/cookies", status_code=204, responses=ADMIN_RESPONSES)
async def upload_cookie(payload: CookieUploadRequest, request: Request) -> Response:
    request.app.state.cookie_store.save_uploaded(payload.cookie)
    return Response(status_code=204)

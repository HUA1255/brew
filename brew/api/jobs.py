"""``/v1/jobs``: create, inspect, list, result and delete."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from brew.api.files import FileMetadata
from brew.api.schemas import NoteMetadata, WechatArticle, XPost
from brew.auth import ADMIN_RESPONSES
from brew.destinations import HEADER_SCHEMAS, conditions, require_match
from brew.errors import ApiError, ErrorResponse
from brew.jobs import SUPPORTED_KINDS, TERMINAL_STATUSES
from brew.store import JobStore
from brew.vision import is_image

router = APIRouter()

CONDITION_PARAMETERS = {
    "parameters": [
        {"in": "header", "name": name, "required": False, **schema}
        for name, schema in HEADER_SCHEMAS.items()
    ]
}

CONFIGURATION_ERRORS = {
    412: {
        "model": ErrorResponse,
        "description": "外发条件不完整、重复、无关或不匹配（DESTINATION_MISMATCH）。",
    },
    503: {
        "model": ErrorResponse,
        "description": "模型或搜索未配置（MODEL_NOT_CONFIGURED / SEARCH_NOT_CONFIGURED）。",
    }
}

SummaryType = Literal["会议", "口述灵感", "课程讲座", "视频", "图文"]
MaterialKind = Literal["transcript", "text", "ocr"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: MaterialKind
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def _content_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("材料内容不能为空")
        return value


class Background(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1)
    author: str | None = Field(default=None, min_length=1)

    @field_validator("title", "author")
    @classmethod
    def _not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("背景字段不能为空")
        return value


class SummaryJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["summary"]
    materials: list[Material] = Field(min_length=1)
    type: SummaryType | None = None
    background: Background | None = None


class CollectJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["collect"]
    url: str = Field(min_length=1)

    @field_validator("url")
    @classmethod
    def _url_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("链接不能为空")
        return value


class ReadImagesJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["read_images"]
    source_job_id: str = Field(min_length=1)
    # Omitted/empty = every image file of the source job, in stored order.
    file_ids: list[str] | None = None

    @field_validator("source_job_id")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("来源任务不能为空")
        return value


class EssayJobRequest(BaseModel):
    """检索并抓取网页后撰写带数字引用的中文短文。"""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["essay"]
    prompt: str = Field(default="", max_length=200)
    avoid_titles: list[str] = Field(default_factory=list, max_length=100)


JobRequest = Annotated[
    Union[SummaryJobRequest, CollectJobRequest, ReadImagesJobRequest, EssayJobRequest],
    Field(discriminator="kind"),
]


class JobResponse(BaseModel):
    id: str
    kind: str
    status: JobStatus
    stage: str
    progress: float
    error: str | None
    error_code: str | None = Field(
        description=(
            "外发条件不匹配不可重试：DESTINATION_MISMATCH。"
            "配置缺失不可重试：MODEL_NOT_CONFIGURED、SEARCH_NOT_CONFIGURED。可重试：SEARCH_UNREACHABLE、"
            "SEARCH_UNAUTHORIZED、SEARCH_RATE_LIMITED、ESSAY_NOT_ENOUGH_SOURCES"
            "（可用页面少于三篇）、ESSAY_NO_CITATIONS（没有有效引用）。模型错误沿用 MODEL_*。"
        )
    )
    retryable: bool
    created_at: str
    updated_at: str
    completed_at: str | None


class JobListResponse(BaseModel):
    items: list[JobResponse]
    total: int


class SummaryResult(BaseModel):
    type: SummaryType
    markdown: str


class CollectResult(NoteMetadata):
    note_id: str
    desc: str
    author_id: str
    # Always present in the collect payload, unlike the resolve response.
    video_url: str | None
    files: list[FileMetadata]


class WechatResult(WechatArticle):
    files: list[FileMetadata]


class XResult(XPost):
    files: list[FileMetadata]


class ReadImage(BaseModel):
    file_id: str
    filename: str
    text: str
    description: str
    # Set only when this one image failed; text/description stay empty and
    # the rest of the images are still returned (ticket #25).
    error_code: str | None = None
    error: str | None = None


class ReadImagesResult(BaseModel):
    source_job_id: str
    images: list[ReadImage]
    material: str


class SummaryJobResult(BaseModel):
    job_id: str
    status: Literal["succeeded"]
    kind: Literal["summary"]
    result: SummaryResult


class CollectJobResult(BaseModel):
    job_id: str
    status: Literal["succeeded"]
    kind: Literal["collect"]
    result: CollectResult | WechatResult | XResult


class ReadImagesJobResult(BaseModel):
    job_id: str
    status: Literal["succeeded"]
    kind: Literal["read_images"]
    result: ReadImagesResult


class EssayReference(BaseModel):
    n: int = Field(ge=1)
    title: str
    url: str
    site: str
    author: str | None = None
    published_at: str | None = None
    accessed_at: str


class EssayImage(BaseModel):
    file_id: str
    caption: str
    reference: int = Field(ge=1, description="对应正文实际引用的 references.n。")


class EssayResult(BaseModel):
    kind: Literal["essay"]
    title: str
    markdown: str = Field(description="正文按首次引用顺序使用 [n]，不含文末参考文献。")
    references: list[EssayReference] = Field(min_length=1)
    images: list[EssayImage] = Field(default_factory=list, max_length=4)
    files: list[FileMetadata] = Field(default_factory=list, max_length=4)


class EssayJobResult(BaseModel):
    job_id: str
    status: Literal["succeeded"]
    kind: Literal["essay"]
    result: EssayResult


class JobResultResponse(
    RootModel[
        Annotated[
            Union[SummaryJobResult, CollectJobResult, ReadImagesJobResult, EssayJobResult],
            Field(discriminator="kind"),
        ]
    ]
):
    """The result envelope, discriminated by the job ``kind``."""


def _store(request: Request) -> JobStore:
    return request.app.state.store


def _get_or_404(store: JobStore, job_id: str, stage: str):
    job = store.get(job_id)
    if job is None:
        raise ApiError(404, "任务不存在", "JOB_NOT_FOUND", stage)
    return job


def _resolve_read_images(
    payload: ReadImagesJobRequest, request: Request
) -> dict[str, Any]:
    """Validate a read_images request and pin the exact files to read.

    The persisted request always carries the resolved file ids, so the worker
    sees a stable order even if files are added or removed later.
    """
    store = _store(request)
    source = store.get(payload.source_job_id)
    if source is None:
        raise ApiError(404, "任务不存在", "JOB_NOT_FOUND", "job")
    if source.status != "succeeded":
        raise ApiError(422, "来源任务尚未成功完成", "INVALID_REQUEST", "validation")

    file_store = request.app.state.file_store
    files = file_store.list_for_job(source.id)
    if not files:
        raise ApiError(422, "来源任务没有可读的图片", "INVALID_REQUEST", "validation")

    if payload.file_ids:
        selected = []
        seen: set[str] = set()
        for file_id in payload.file_ids:
            if file_id in seen:
                continue
            seen.add(file_id)
            record = file_store.get(source.id, file_id)
            if record is None:
                raise ApiError(404, "文件不存在", "FILE_NOT_FOUND", "file")
            if not is_image(record):
                raise ApiError(
                    422,
                    f"文件不是图片：{record.filename}",
                    "INVALID_REQUEST",
                    "validation",
                )
            selected.append(record)
    else:
        selected = [record for record in files if is_image(record)]
        if not selected:
            raise ApiError(
                422, "来源任务没有可读的图片", "INVALID_REQUEST", "validation"
            )

    return {
        "kind": "read_images",
        "source_job_id": source.id,
        "file_ids": [record.id for record in selected],
    }


@router.post(
    "/jobs", status_code=201, response_model=JobResponse, responses=CONFIGURATION_ERRORS,
    openapi_extra=CONDITION_PARAMETERS,
)
def create_job(payload: JobRequest, request: Request) -> dict[str, Any]:
    store = _store(request)
    pins = conditions(request.headers)
    require_match(request.app.state.settings, payload.kind, pins)
    request.app.state.worker.require_configured(payload.kind)
    request_data = payload.model_dump(mode="json")
    if isinstance(payload, ReadImagesJobRequest):
        request_data = _resolve_read_images(payload, request)
    job = store.create(payload.kind, request_data, destinations=pins)
    request.app.state.worker.submit(job.id)
    return job.public()


@router.get("/jobs", response_model=JobListResponse)
def list_jobs(
    request: Request,
    status: JobStatus | None = None,
    kind: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    if kind is not None and kind not in SUPPORTED_KINDS:
        raise ApiError(400, f"不支持的任务类型：{kind}", "UNSUPPORTED_KIND", "job")
    jobs, total = _store(request).list(
        status=status, kind=kind, limit=limit, offset=offset
    )
    return {"items": [job.public() for job in jobs], "total": total}


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    job = _get_or_404(_store(request), job_id, "job")
    return job.public()


@router.get("/jobs/{job_id}/result", response_model=JobResultResponse)
def get_job_result(job_id: str, request: Request) -> dict[str, Any]:
    job = _get_or_404(_store(request), job_id, "result")
    if job.status != "succeeded":
        raise ApiError(409, "任务尚未成功完成", "JOB_NOT_SUCCEEDED", "result")
    return {
        "job_id": job.id,
        "status": "succeeded",
        "kind": job.kind,
        "result": job.result or {},
    }


RETRY_NOT_ALLOWED = "只有失败且可重试的任务才能重试"
CANCEL_NOT_ALLOWED = "只有排队中或运行中的任务可以取消"


@router.post(
    "/jobs/{job_id}/cancel", response_model=JobResponse, responses=ADMIN_RESPONSES
)
def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    job = _get_or_404(store, job_id, "cancel")
    if job.status not in ("queued", "running"):
        raise ApiError(409, CANCEL_NOT_ALLOWED, "JOB_NOT_CANCELLABLE", "cancel")
    cancelled = store.cancel(job_id)
    if cancelled is None:
        # The job reached a terminal state between the read and the update.
        raise ApiError(409, CANCEL_NOT_ALLOWED, "JOB_NOT_CANCELLABLE", "cancel")
    request.app.state.worker.discard(job_id)
    return cancelled.public()


@router.post(
    "/jobs/{job_id}/retry", response_model=JobResponse, responses=CONFIGURATION_ERRORS,
    openapi_extra=CONDITION_PARAMETERS,
)
def retry_job(job_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    job = _get_or_404(store, job_id, "retry")
    pins = conditions(request.headers)
    require_match(request.app.state.settings, job.kind, job.destinations)
    require_match(request.app.state.settings, job.kind, pins)
    if job.status != "failed" or not job.retryable:
        raise ApiError(409, RETRY_NOT_ALLOWED, "JOB_NOT_RETRYABLE", "retry")
    request.app.state.worker.require_configured(job.kind)
    retried = store.retry(job_id, destinations=pins)
    if retried is None:
        raise ApiError(409, RETRY_NOT_ALLOWED, "JOB_NOT_RETRYABLE", "retry")
    request.app.state.worker.submit(job_id)
    return retried.public()


@router.delete(
    "/jobs/{job_id}",
    status_code=204,
    response_class=Response,
    responses=ADMIN_RESPONSES,
)
def delete_job(job_id: str, request: Request) -> Response:
    store = _store(request)
    job = _get_or_404(store, job_id, "delete")
    if job.status not in TERMINAL_STATUSES:
        raise ApiError(409, "任务仍在进行中", "JOB_ACTIVE", "delete")
    removed = request.app.state.file_store.delete_for_job(job_id)
    for record in removed:
        if record.stored_path:
            Path(record.stored_path).unlink(missing_ok=True)
    shutil.rmtree(
        Path(request.app.state.settings.data_dir) / "jobs" / job_id,
        ignore_errors=True,
    )
    store.delete(job_id)
    return Response(status_code=204)

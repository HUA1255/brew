"""``/v1/jobs``: create, inspect, list, result and delete."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from brew.errors import ApiError
from brew.jobs import SUPPORTED_KINDS, TERMINAL_STATUSES
from brew.store import JobStore

router = APIRouter()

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


JobRequest = Annotated[
    Union[SummaryJobRequest, CollectJobRequest], Field(discriminator="kind")
]


class JobResponse(BaseModel):
    id: str
    kind: str
    status: JobStatus
    stage: str
    progress: float
    error: str | None
    error_code: str | None
    retryable: bool
    created_at: str
    updated_at: str
    completed_at: str | None


class JobListResponse(BaseModel):
    items: list[JobResponse]
    total: int


class JobResultResponse(BaseModel):
    job_id: str
    status: Literal["succeeded"]
    kind: str
    result: dict[str, Any]


def _store(request: Request) -> JobStore:
    return request.app.state.store


def _get_or_404(store: JobStore, job_id: str, stage: str):
    job = store.get(job_id)
    if job is None:
        raise ApiError(404, "任务不存在", "JOB_NOT_FOUND", stage)
    return job


@router.post("/jobs", status_code=201, response_model=JobResponse)
def create_job(payload: JobRequest, request: Request) -> dict[str, Any]:
    store = _store(request)
    job = store.create(payload.kind, payload.model_dump(mode="json"))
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


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse)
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


@router.post("/jobs/{job_id}/retry", response_model=JobResponse)
def retry_job(job_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    job = _get_or_404(store, job_id, "retry")
    if job.status != "failed" or not job.retryable:
        raise ApiError(409, RETRY_NOT_ALLOWED, "JOB_NOT_RETRYABLE", "retry")
    retried = store.retry(job_id)
    if retried is None:
        raise ApiError(409, RETRY_NOT_ALLOWED, "JOB_NOT_RETRYABLE", "retry")
    request.app.state.worker.submit(job_id)
    return retried.public()


@router.delete("/jobs/{job_id}", status_code=204, response_class=Response)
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

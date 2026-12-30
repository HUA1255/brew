"""``/v1/jobs/{job_id}/files``: list, download and delete collected media."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from brew.auth import ADMIN_RESPONSES
from brew.errors import ApiError
from brew.store import FileRecord

router = APIRouter()

FILE_NOT_FOUND = "文件不存在"


class FileMetadata(BaseModel):
    id: str
    filename: str
    content_type: str | None
    size_bytes: int
    sha256: str | None
    created_at: str
    download_url: str


class FileListResponse(BaseModel):
    items: list[FileMetadata]
    total: int


def _require_job(request: Request, job_id: str) -> None:
    if request.app.state.store.get(job_id) is None:
        raise ApiError(404, "任务不存在", "JOB_NOT_FOUND", "file")


def _require_file(request: Request, job_id: str, file_id: str) -> FileRecord:
    record = request.app.state.file_store.get(job_id, file_id)
    if record is None:
        raise ApiError(404, FILE_NOT_FOUND, "FILE_NOT_FOUND", "file")
    return record


@router.get("/jobs/{job_id}/files", response_model=FileListResponse)
def list_job_files(job_id: str, request: Request) -> dict:
    _require_job(request, job_id)
    items = [
        record.public()
        for record in request.app.state.file_store.list_for_job(job_id)
    ]
    return {"items": items, "total": len(items)}


@router.get("/jobs/{job_id}/files/{file_id}/content")
def download_job_file(job_id: str, file_id: str, request: Request) -> Response:
    _require_job(request, job_id)
    record = _require_file(request, job_id, file_id)
    path = Path(record.stored_path)
    if not path.is_file():
        raise ApiError(404, FILE_NOT_FOUND, "FILE_NOT_FOUND", "file")
    return Response(
        content=path.read_bytes(),
        media_type=record.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{record.filename}"'
        },
    )


@router.delete(
    "/jobs/{job_id}/files/{file_id}",
    status_code=204,
    response_class=Response,
    responses=ADMIN_RESPONSES,
)
def delete_job_file(job_id: str, file_id: str, request: Request) -> Response:
    _require_job(request, job_id)
    record = request.app.state.file_store.delete(job_id, file_id)
    if record is None:
        raise ApiError(404, FILE_NOT_FOUND, "FILE_NOT_FOUND", "file")
    if record.stored_path:
        Path(record.stored_path).unlink(missing_ok=True)
    return Response(status_code=204)

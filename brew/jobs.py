"""Job vocabulary, models and per-error retryability."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})

STAGES = (
    "queued",
    "plan",
    "search",
    "fetch",
    "write",
    "classify",
    "summarize",
    "resolve",
    "download",
    "read",
    "done",
    "failed",
    "cancelled",
)

JOB_KINDS = ("summary", "collect", "read_images", "essay")
SUPPORTED_KINDS = JOB_KINDS

NON_RETRYABLE_ERROR_CODES = frozenset(
    {
        "X_DELETED",
        "X_PROTECTED",
        "X_SUSPENDED",
        "WECHAT_DELETED",
        "WECHAT_BLOCKED",
        "DESTINATION_MISMATCH",
        "MODEL_NOT_CONFIGURED",
        "SEARCH_NOT_CONFIGURED",
        "INVALID_URL",
        "UNSUPPORTED_URL",
        "MODEL_NOT_FOUND",
        "UNSUPPORTED_FORMAT",
        "UNSUPPORTED_KIND",
        "INVALID_REQUEST",
        "INVALID_IMAGE",
        "TASK_CANCELLED",
        "FILE_NOT_FOUND",
        "JOB_NOT_FOUND",
    }
)


def is_retryable_error(error_code: str | None) -> bool:
    return bool(error_code) and error_code not in NON_RETRYABLE_ERROR_CODES


def utc_now() -> str:
    return utc_now_datetime().isoformat()


def utc_now_datetime() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    status: str
    stage: str
    progress: float
    error: str | None
    error_code: str | None
    retryable: bool
    request: dict[str, Any]
    destinations: dict[str, str] | None
    result: dict[str, Any] | None
    created_at: str
    updated_at: str
    completed_at: str | None

    @classmethod
    def from_row(cls, row) -> "Job":
        return cls(
            id=row["id"],
            kind=row["kind"],
            status=row["status"],
            stage=row["stage"],
            progress=float(row["progress"]),
            error=row["error"],
            error_code=row["error_code"],
            retryable=bool(row["retryable"]),
            request=json.loads(row["request_json"]),
            destinations=(
                json.loads(row["destinations_json"])
                if row["destinations_json"] is not None else None
            ),
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "error": self.error,
            "error_code": self.error_code,
            "retryable": self.retryable,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "completed_at": self.completed_at,
        }

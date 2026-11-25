"""Thread-safe job persistence on top of SQLite."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from brew import db
from brew.jobs import Job, is_retryable_error, utc_now


class JobStore:
    def __init__(self, db_path: Path):
        self._lock = threading.RLock()
        self._conn = db.connect(db_path)
        db.init_schema(self._conn)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def ping(self) -> bool:
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()
        return True

    def create(self, kind: str, request: dict[str, Any]) -> Job:
        now = utc_now()
        job_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (id, kind, status, stage, progress, retryable,
                                  request_json, created_at, updated_at)
                VALUES (?, ?, 'queued', 'queued', 0.0, 0, ?, ?, ?)
                """,
                (job_id, kind, json.dumps(request, ensure_ascii=False), now, now),
            )
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return Job.from_row(row) if row is not None else None

    def list(
        self,
        *,
        status: str | None = None,
        kind: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if kind is not None:
            clauses.append("kind = ?")
            params.append(kind)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM jobs{where}", params
            ).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM jobs{where} ORDER BY created_at ASC, id ASC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [Job.from_row(row) for row in rows], int(total)

    def mark_running(self, job_id: str, stage: str, progress: float) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'running', stage = ?, progress = ?, updated_at = ?
                 WHERE id = ? AND status = 'queued'
                """,
                (stage, progress, utc_now(), job_id),
            )
        return cursor.rowcount > 0

    def advance(self, job_id: str, stage: str, progress: float) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                   SET stage = ?, progress = ?, updated_at = ?
                 WHERE id = ? AND status = 'running'
                """,
                (stage, progress, utc_now(), job_id),
            )

    def complete(self, job_id: str, result: dict[str, Any]) -> bool:
        now = utc_now()
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'succeeded', stage = 'done', progress = 1.0,
                       error = NULL, error_code = NULL, retryable = 0,
                       result_json = ?, updated_at = ?, completed_at = ?
                 WHERE id = ? AND status = 'running'
                """,
                (json.dumps(result, ensure_ascii=False), now, now, job_id),
            )
        return cursor.rowcount > 0

    def fail(self, job_id: str, error: str, error_code: str) -> bool:
        now = utc_now()
        retryable = is_retryable_error(error_code)
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'failed', stage = 'failed', progress = 1.0,
                       error = ?, error_code = ?, retryable = ?,
                       updated_at = ?, completed_at = ?
                 WHERE id = ? AND status IN ('queued', 'running')
                """,
                (error, error_code, int(retryable), now, now, job_id),
            )
        return cursor.rowcount > 0

    def reset_running_to_queued(self) -> list[str]:
        """Restart recovery: unfinished jobs rerun from the beginning."""
        now = utc_now()
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM jobs WHERE status = 'running' ORDER BY created_at ASC, id ASC"
            ).fetchall()
            self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'queued', stage = 'queued', progress = 0.0,
                       error = NULL, error_code = NULL, retryable = 0,
                       result_json = NULL, completed_at = NULL, updated_at = ?
                 WHERE status = 'running'
                """,
                (now,),
            )
        return [row["id"] for row in rows]

    def queued_job_ids(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at ASC, id ASC"
            ).fetchall()
        return [row["id"] for row in rows]

    def delete(self, job_id: str) -> bool:
        with self._lock:
            cursor = self._conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cursor.rowcount > 0

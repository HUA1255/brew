"""Thread-safe job and file persistence on top of SQLite."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from brew import db
from brew.jobs import Job, TERMINAL_STATUSES, is_retryable_error, utc_now


class _StoreBase:
    """Shared SQLite connection lifecycle for JobStore and FileStore."""

    def __init__(self, db_path: Path):
        self._lock = threading.RLock()
        self._closed = False
        self._conn = db.connect(db_path)
        db.init_schema(self._conn)

    def close(self) -> None:
        """Close the connection; later reads return empty and writes no-op.

        The worker thread may still be inside an in-flight model call when
        shutdown gives up on it, so every method checks ``_closed`` under the
        lock and refuses to touch the closed connection.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()


class JobStore(_StoreBase):
    def __init__(self, db_path: Path):
        super().__init__(db_path)
        # Bind identity to the persisted jobs, including on in-place upgrades.
        self._conn.execute(
            "INSERT OR IGNORE INTO node_identity VALUES (1, ?)", (str(uuid.uuid4()),)
        )
        self.instance_id = self._conn.execute(
            "SELECT instance_id FROM node_identity WHERE singleton = 1"
        ).fetchone()["instance_id"]

    def ping(self) -> bool:
        with self._lock:
            if self._closed:
                return False
            self._conn.execute("SELECT 1").fetchone()
        return True

    def create(
        self, kind: str, request: dict[str, Any], *,
        destinations: dict[str, str] | None = None,
    ) -> Job:
        now = utc_now()
        job_id = str(uuid.uuid4())
        with self._lock:
            if self._closed:
                raise RuntimeError("任务存储已关闭")
            self._conn.execute(
                """
                INSERT INTO jobs (id, kind, status, stage, progress, retryable,
                                  request_json, destinations_json, created_at, updated_at)
                VALUES (?, ?, 'queued', 'queued', 0.0, 0, ?, ?, ?, ?)
                """,
                (
                    job_id, kind, json.dumps(request, ensure_ascii=False),
                    json.dumps(destinations) if destinations else None, now, now,
                ),
            )
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            if self._closed:
                return None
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
            if self._closed:
                return [], 0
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
            if self._closed:
                return False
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
            if self._closed:
                return
            self._conn.execute(
                """
                UPDATE jobs
                   SET stage = ?, progress = ?, updated_at = ?
                 WHERE id = ? AND status = 'running'
                """,
                (stage, progress, utc_now(), job_id),
            )

    def complete_with_files(self, job_id: str, files, build_result) -> bool:
        """Publish optional files and the result together, unless cancelled."""
        with self._lock:
            if self._closed:
                return False
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                job = self.get(job_id)
                if job is None or job.status != "running":
                    return False
                saved = set()
                for record in files:
                    try:
                        FileStore.insert(self._conn, record)
                    except sqlite3.Error:
                        if not self._conn.in_transaction:
                            raise
                        Path(record.stored_path).unlink(missing_ok=True)
                    else:
                        saved.add(record.id)
                return self.complete(job_id, build_result(saved))

    def complete(self, job_id: str, result: dict[str, Any]) -> bool:
        now = utc_now()
        with self._lock:
            if self._closed:
                return False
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
            if self._closed:
                return False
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

    def retry(
        self, job_id: str, *, destinations: dict[str, str] | None = None,
    ) -> Job | None:
        """Reset a failed retryable job to ``queued`` under the same id."""
        now = utc_now()
        with self._lock:
            if self._closed:
                return None
            cursor = self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'queued', stage = 'queued', progress = 0.0,
                       error = NULL, error_code = NULL, retryable = 0,
                       result_json = NULL, completed_at = NULL, updated_at = ?,
                       destinations_json = COALESCE(destinations_json, ?)
                 WHERE id = ? AND status = 'failed' AND retryable = 1
                """,
                (now, json.dumps(destinations) if destinations else None, job_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get(job_id)

    def cancel(self, job_id: str) -> Job | None:
        """Cancel a queued/running job; returns the cancelled job or None."""
        now = utc_now()
        with self._lock:
            if self._closed:
                return None
            cursor = self._conn.execute(
                """
                UPDATE jobs
                   SET status = 'cancelled', stage = 'cancelled', progress = 1.0,
                       error = NULL, error_code = 'TASK_CANCELLED', retryable = 0,
                       updated_at = ?, completed_at = ?
                 WHERE id = ? AND status IN ('queued', 'running')
                """,
                (now, now, job_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get(job_id)

    def reset_running_to_queued(self) -> list[str]:
        """Restart recovery: unfinished jobs rerun from the beginning."""
        now = utc_now()
        with self._lock:
            if self._closed:
                return []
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
            if self._closed:
                return []
            rows = self._conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at ASC, id ASC"
            ).fetchall()
        return [row["id"] for row in rows]

    def delete(self, job_id: str) -> bool:
        with self._lock:
            if self._closed:
                return False
            cursor = self._conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cursor.rowcount > 0


def _parse_timestamp(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


@dataclass(frozen=True)
class FileRecord:
    """One stored media file belonging to a job."""

    id: str
    job_id: str
    filename: str
    content_type: str | None
    size_bytes: int
    sha256: str | None
    stored_path: str
    created_at: str

    @classmethod
    def from_row(cls, row) -> "FileRecord":
        return cls(
            id=row["id"],
            job_id=row["job_id"],
            filename=row["filename"],
            content_type=row["content_type"],
            size_bytes=int(row["size_bytes"]),
            sha256=row["sha256"],
            stored_path=row["stored_path"] or "",
            created_at=row["created_at"],
        )

    def public(self) -> dict[str, Any]:
        """Metadata for the HTTP API; the internal path never escapes."""
        return {
            "id": self.id,
            "filename": self.filename,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "created_at": self.created_at,
            "download_url": f"/v1/jobs/{self.job_id}/files/{self.id}/content",
        }


class FileStore(_StoreBase):
    """Thread-safe persisted metadata for downloaded job files."""

    @staticmethod
    def insert(connection, record: FileRecord):
        connection.execute(
            """INSERT INTO files (id, job_id, filename, content_type,
                                  size_bytes, sha256, stored_path, created_at)
               VALUES (:id, :job_id, :filename, :content_type,
                       :size_bytes, :sha256, :stored_path, :created_at)""",
            vars(record),
        )

    def create(
        self,
        *,
        job_id: str,
        filename: str,
        content_type: str | None,
        size_bytes: int,
        sha256: str | None,
        stored_path: str,
        created_at: str,
    ) -> FileRecord:
        file_id = str(uuid.uuid4())
        with self._lock:
            if self._closed:
                raise RuntimeError("文件存储已关闭")
            self.insert(self._conn, FileRecord(
                file_id, job_id, filename, content_type, size_bytes,
                sha256, stored_path, created_at,
            ))
        record = self.get(job_id, file_id)
        assert record is not None
        return record

    def get(self, job_id: str, file_id: str) -> FileRecord | None:
        with self._lock:
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT * FROM files WHERE id = ? AND job_id = ?",
                (file_id, job_id),
            ).fetchone()
        return FileRecord.from_row(row) if row is not None else None

    def list_for_job(self, job_id: str) -> list[FileRecord]:
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                "SELECT * FROM files WHERE job_id = ? ORDER BY rowid ASC",
                (job_id,),
            ).fetchall()
        return [FileRecord.from_row(row) for row in rows]

    def delete(self, job_id: str, file_id: str) -> FileRecord | None:
        with self._lock:
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT * FROM files WHERE id = ? AND job_id = ?",
                (file_id, job_id),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        return FileRecord.from_row(row)

    def delete_for_job(self, job_id: str) -> list[FileRecord]:
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                "SELECT * FROM files WHERE job_id = ?", (job_id,)
            ).fetchall()
            self._conn.execute("DELETE FROM files WHERE job_id = ?", (job_id,))
        return [FileRecord.from_row(row) for row in rows]

    def delete_by_id(self, file_id: str) -> FileRecord | None:
        with self._lock:
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT * FROM files WHERE id = ?", (file_id,)
            ).fetchone()
            if row is None:
                return None
            self._conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        return FileRecord.from_row(row)

    def expired(self, cutoff: datetime) -> list[FileRecord]:
        """Files older than ``cutoff`` whose job is no longer active."""
        cutoff = (
            cutoff.replace(tzinfo=timezone.utc)
            if cutoff.tzinfo is None
            else cutoff
        )
        with self._lock:
            if self._closed:
                return []
            rows = self._conn.execute(
                """
                SELECT files.*, jobs.status AS job_status
                  FROM files JOIN jobs ON jobs.id = files.job_id
                 ORDER BY files.rowid ASC
                """
            ).fetchall()
        expired: list[FileRecord] = []
        for row in rows:
            if row["job_status"] not in TERMINAL_STATUSES:
                continue
            created_at = _parse_timestamp(row["created_at"])
            if created_at is not None and created_at < cutoff:
                expired.append(FileRecord.from_row(row))
        return expired

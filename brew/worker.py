"""In-process single-thread worker that dispatches jobs by kind."""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
from pathlib import Path

from brew.collect import collect_note
from brew.config import Settings
from brew.errors import ApiError
from brew.jobs import utc_now_datetime
from brew.llm import LLMClient, LLMError
from brew.store import FileStore, JobStore
from brew.summary import (
    CLASSIFY_PROMPT,
    CLASSIFY_SYSTEM,
    FALLBACK_NOTE,
    FALLBACK_TYPE,
    SUMMARY_SYSTEM,
    build_summary_prompt,
    classify_text,
    parse_type,
)
from brew.vision import (
    READ_PROMPT,
    READ_SYSTEM,
    build_material,
    image_data_url,
    parse_vision_reply,
)

logger = logging.getLogger("brew.worker")

CLASSIFY_STAGE = "classify"
SUMMARIZE_STAGE = "summarize"
COLLECT_STAGE = "resolve"
DOWNLOAD_STAGE = "download"
READ_STAGE = "read"

# A worker stuck in a model call must not stall shutdown forever. After this
# grace period the store is closed, and its write guards keep the abandoned
# worker from publishing a terminal state.
STOP_JOIN_TIMEOUT = 1.0


class Worker:
    def __init__(
        self,
        store: JobStore,
        settings: Settings,
        *,
        llm_transport=None,
        session_id: str | None = None,
        file_store: FileStore | None = None,
        fetcher=None,
        limiter=None,
        cookie_store=None,
        clock=None,
    ):
        self._store = store
        self._settings = settings
        self._llm_transport = llm_transport
        self._session_id = session_id
        self._file_store = file_store
        self._fetcher = fetcher
        self._limiter = limiter
        self._cookie_store = cookie_store
        self._clock = clock or utc_now_datetime
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._queue_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._current_job_id: str | None = None

    # -- lifecycle -----------------------------------------------------
    def start(self) -> None:
        self._store.reset_running_to_queued()
        for job_id in self._store.queued_job_ids():
            self.submit(job_id)
        self._thread = threading.Thread(
            target=self._loop, name="brew-worker", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._queue_lock:
            self._queue.put(None)
        thread = self._thread
        if thread is not None:
            thread.join(timeout=STOP_JOIN_TIMEOUT)

    # -- introspection -------------------------------------------------
    def submit(self, job_id: str) -> None:
        with self._queue_lock:
            self._queue.put(job_id)

    def discard(self, job_id: str) -> None:
        """Remove a queued job id from the in-memory queue (best effort).

        The worker re-reads the job row before starting, so a job cancelled
        while it is being dequeued is still skipped.
        """
        with self._queue_lock:
            retained: list[str | None] = []
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item != job_id:
                    retained.append(item)
            for item in retained:
                self._queue.put(item)

    def queue_length(self) -> int:
        return self._queue.qsize()

    def current_job_id(self) -> str | None:
        with self._lock:
            return self._current_job_id

    # -- loop ----------------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is None:
                break
            try:
                self._process(item)
            except Exception:  # pragma: no cover - defensive
                logger.exception("worker crashed while processing %s", item)

    def _process(self, job_id: str) -> None:
        job = self._store.get(job_id)
        if job is None or job.status != "queued":
            return

        if job.kind == "summary":
            self._process_summary(job)
        elif job.kind == "collect":
            self._process_collect(job)
        elif job.kind == "read_images":
            self._process_read_images(job)
        else:
            self._store.fail(
                job_id, f"不支持的任务类型：{job.kind}", "UNSUPPORTED_KIND"
            )

    def _process_summary(self, job) -> None:
        job_id = job.id
        explicit_type = job.request.get("type")
        if explicit_type:
            initial_stage, initial_progress = SUMMARIZE_STAGE, 0.6
        else:
            initial_stage, initial_progress = CLASSIFY_STAGE, 0.2
        if not self._store.mark_running(job_id, initial_stage, initial_progress):
            return

        with self._lock:
            self._current_job_id = job_id
        try:
            result = asyncio.run(self._run_summary(job))
        except LLMError as exc:
            logger.warning("job %s failed: %s %s", job_id, exc.error_code, exc.detail)
            self._store.fail(job_id, exc.detail, exc.error_code)
        except Exception as exc:
            logger.exception("job %s crashed", job_id)
            self._store.fail(job_id, f"任务执行失败：{exc}", "TASK_FAILED")
        else:
            self._store.complete(job_id, result)
        finally:
            with self._lock:
                self._current_job_id = None

    async def _run_summary(self, job) -> dict:
        request = job.request
        explicit_type = request.get("type")
        fallback = False
        summary_type: str
        async with LLMClient(
            self._settings.opencode_base,
            self._settings.opencode_api_key,
            self._settings.summary_model,
            transport=self._llm_transport,
            timeout=self._settings.http_timeout,
            session_id=self._session_id,
        ) as client:
            if explicit_type:
                summary_type = explicit_type
            else:
                reply = await client.complete(
                    [
                        {"role": "system", "content": CLASSIFY_SYSTEM},
                        {
                            "role": "user",
                            "content": CLASSIFY_PROMPT.format(
                                transcript=classify_text(request["materials"])
                            ),
                        },
                    ],
                    temperature=0.0,
                )
                detected = parse_type(reply)
                if detected is None:
                    summary_type = FALLBACK_TYPE
                    fallback = True
                else:
                    summary_type = detected
                self._store.advance(job.id, SUMMARIZE_STAGE, 0.6)

            prompt = build_summary_prompt(
                summary_type, request["materials"], request.get("background")
            )
            markdown = await client.complete(
                [
                    {"role": "system", "content": SUMMARY_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
            )

        if fallback:
            markdown = FALLBACK_NOTE + markdown
        return {"type": summary_type, "markdown": markdown}

    def _process_collect(self, job) -> None:
        job_id = job.id
        if not self._store.mark_running(job_id, COLLECT_STAGE, 0.2):
            return

        with self._lock:
            self._current_job_id = job_id
        try:
            result = asyncio.run(self._run_collect(job))
        except ApiError as exc:
            logger.warning("job %s failed: %s %s", job_id, exc.error_code, exc.detail)
            self._store.fail(job_id, exc.detail, exc.error_code)
        except Exception as exc:
            logger.exception("job %s crashed", job_id)
            self._store.fail(job_id, f"任务执行失败：{exc}", "TASK_FAILED")
        else:
            self._store.complete(job_id, result)
        finally:
            with self._lock:
                self._current_job_id = None

    def _job_is_running(self, job_id: str) -> bool:
        current = self._store.get(job_id)
        return current is not None and current.status == "running"

    async def _run_collect(self, job) -> dict:
        if self._file_store is None or self._fetcher is None or self._limiter is None:
            raise RuntimeError("采集任务缺少文件存储或网络组件")
        return await collect_note(
            self._fetcher,
            self._limiter,
            job.request["url"],
            job_id=job.id,
            data_dir=self._settings.data_dir,
            file_store=self._file_store,
            clock=self._clock,
            cookie_store=self._cookie_store,
            is_active=lambda: self._job_is_running(job.id),
            on_parsed=lambda: self._store.advance(job.id, DOWNLOAD_STAGE, 0.5),
        )

    def _process_read_images(self, job) -> None:
        job_id = job.id
        if not self._store.mark_running(job_id, READ_STAGE, 0.2):
            return

        with self._lock:
            self._current_job_id = job_id
        try:
            result = asyncio.run(self._run_read_images(job))
        except (LLMError, ApiError) as exc:
            logger.warning(
                "job %s failed: %s %s", job_id, exc.error_code, exc.detail
            )
            self._store.fail(job_id, exc.detail, exc.error_code)
        except Exception as exc:
            logger.exception("job %s crashed", job_id)
            self._store.fail(job_id, f"任务执行失败：{exc}", "TASK_FAILED")
        else:
            self._store.complete(job_id, result)
        finally:
            with self._lock:
                self._current_job_id = None

    async def _run_read_images(self, job) -> dict:
        if self._file_store is None:
            raise RuntimeError("读图任务缺少文件存储")
        request = job.request
        source_job_id = request["source_job_id"]
        file_ids = request["file_ids"]
        if not file_ids:
            raise ApiError(422, "没有可读的图片", "INVALID_REQUEST", "validation")
        images: list[dict] = []
        async with LLMClient(
            self._settings.opencode_base,
            self._settings.opencode_api_key,
            self._settings.vision_model,
            transport=self._llm_transport,
            timeout=self._settings.http_timeout,
            session_id=self._session_id,
        ) as client:
            for position, file_id in enumerate(file_ids, start=1):
                if not self._job_is_running(job.id):
                    # Cancelled mid-run: do not publish a partial result.
                    break
                record = self._file_store.get(source_job_id, file_id)
                if record is None or not record.stored_path:
                    raise ApiError(404, "文件不存在", "FILE_NOT_FOUND", "file")
                try:
                    payload = Path(record.stored_path).read_bytes()
                except OSError as exc:
                    raise ApiError(
                        404, "文件不存在", "FILE_NOT_FOUND", "file"
                    ) from exc

                reply = await client.complete_vision(
                    READ_PROMPT,
                    image_data_url(record, payload),
                    system=READ_SYSTEM,
                    temperature=0.0,
                )
                parsed = parse_vision_reply(reply)
                if parsed is None:
                    raise LLMError(
                        "MODEL_BAD_RESPONSE",
                        "读图模型返回的 JSON 看不懂（缺少 text/description）",
                    )
                text, description = parsed
                images.append(
                    {
                        "file_id": record.id,
                        "filename": record.filename,
                        "text": text,
                        "description": description,
                    }
                )
                self._store.advance(
                    job.id, READ_STAGE, 0.2 + 0.8 * position / len(file_ids)
                )

        return {
            "source_job_id": source_job_id,
            "images": images,
            "material": build_material(images),
        }

"""In-process single-thread worker that dispatches jobs by kind."""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
from pathlib import Path

from brew import essay
from brew.collect import collect_note, reset_staging, staging_dir
from brew.config import Settings
from brew.destinations import require_match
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
    ImageConversionError,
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

# Maps a job kind to the Worker method that runs it. Keeping the mapping here
# (checked against jobs.JOB_KINDS by the tests) means a new kind needs one
# entry instead of another if/elif arm.
JOB_KIND_HANDLERS = {
    "essay": "_process_essay",
    "summary": "_process_summary",
    "collect": "_process_collect",
    "read_images": "_process_read_images",
}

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
        search_transport=None,
        page_transport=None,
        session_id: str | None = None,
        file_store: FileStore | None = None,
        fetcher=None,
        limiter=None,
        links=None,
        cookie_store=None,
        clock=None,
    ):
        self._store = store
        self._settings = settings
        self._llm_transport = llm_transport
        self._search_transport = search_transport
        self._page_transport = page_transport
        self._session_id = session_id
        self._file_store = file_store
        self._fetcher = fetcher
        self._limiter = limiter
        self._links = links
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
    def require_configured(self, kind: str) -> None:
        """Check dependencies before accepting work or resuming stored jobs."""
        if kind in ("summary", "essay") and not self._settings.summary_configured:
            raise ApiError(503, "请配置文本模型和密钥", "MODEL_NOT_CONFIGURED", "model")
        if kind == "read_images" and not self._settings.vision_configured:
            raise ApiError(503, "请配置视觉模型和密钥", "MODEL_NOT_CONFIGURED", "model")
        if kind == "essay" and not self._settings.search_configured:
            raise ApiError(503, "请配置搜索服务和密钥", "SEARCH_NOT_CONFIGURED", "search")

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

        # Stored work may have been accepted under different settings.
        try:
            require_match(self._settings, job.kind, job.destinations)
            self.require_configured(job.kind)
        except ApiError as exc:
            self._store.fail(job_id, exc.detail, exc.error_code)
            return

        handler_name = JOB_KIND_HANDLERS.get(job.kind)
        if handler_name is None:
            self._store.fail(
                job_id, f"不支持的任务类型：{job.kind}", "UNSUPPORTED_KIND"
            )
            return
        getattr(self, handler_name)(job)

    def _execute(
        self,
        job,
        *,
        initial_stage: str,
        initial_progress: float,
        run,
    ) -> None:
        """Run one job through its lifecycle: mark running, fail or complete."""
        job_id = job.id
        if not self._store.mark_running(job_id, initial_stage, initial_progress):
            return

        with self._lock:
            self._current_job_id = job_id
        staging = staging_dir(self._settings.data_dir, job_id) if job.kind == "essay" else None
        completed = False
        try:
            if staging is not None:
                reset_staging(staging)
            result = asyncio.run(run(job))
            if staging is not None:
                records, build_result = result
                completed = self._store.complete_with_files(job_id, records, build_result)
            else:
                self._store.complete(job_id, result)
        except (LLMError, ApiError) as exc:
            logger.warning(
                "job %s failed: %s %s", job_id, exc.error_code, exc.detail
            )
            self._store.fail(job_id, exc.detail, exc.error_code)
        except Exception as exc:
            logger.exception("job %s crashed", job_id)
            self._store.fail(job_id, f"任务执行失败：{exc}", "TASK_FAILED")
        finally:
            if staging is not None and not completed:
                reset_staging(staging)
            with self._lock:
                self._current_job_id = None

    def _process_essay(self, job) -> None:
        self._execute(job, initial_stage="plan", initial_progress=0.1, run=self._run_essay)

    async def _run_essay(self, job) -> tuple:
        def advance(stage, progress):
            if not self._job_is_running(job.id):
                raise ApiError(409, "任务已取消", "TASK_CANCELLED", stage)
            self._store.advance(job.id, stage, progress)

        async with LLMClient(
            self._settings.opencode_base,
            self._settings.opencode_api_key,
            self._settings.summary_model,
            transport=self._llm_transport,
            timeout=self._settings.http_timeout,
            session_id=self._session_id,
        ) as client:
            return await essay.generate(
                job.request, client, self._settings, advance,
                job_id=job.id, clock=self._clock,
                search_transport=self._search_transport,
                page_transport=self._page_transport,
            )

    def _process_summary(self, job) -> None:
        explicit_type = job.request.get("type")
        if explicit_type:
            initial_stage, initial_progress = SUMMARIZE_STAGE, 0.6
        else:
            initial_stage, initial_progress = CLASSIFY_STAGE, 0.2
        self._execute(
            job,
            initial_stage=initial_stage,
            initial_progress=initial_progress,
            run=self._run_summary,
        )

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
        self._execute(
            job,
            initial_stage=COLLECT_STAGE,
            initial_progress=0.2,
            run=self._run_collect,
        )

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
            links=self._links,
            job_id=job.id,
            data_dir=self._settings.data_dir,
            file_store=self._file_store,
            clock=self._clock,
            cookie_store=self._cookie_store,
            is_active=lambda: self._job_is_running(job.id),
            on_parsed=lambda: self._store.advance(job.id, DOWNLOAD_STAGE, 0.5),
        )

    def _process_read_images(self, job) -> None:
        self._execute(
            job,
            initial_stage=READ_STAGE,
            initial_progress=0.2,
            run=self._run_read_images,
        )

    async def _run_read_images(self, job) -> dict:
        if self._file_store is None:
            raise RuntimeError("读图任务缺少文件存储")
        request = job.request
        source_job_id = request["source_job_id"]
        file_ids = request["file_ids"]
        if not file_ids:
            raise ApiError(422, "没有可读的图片", "INVALID_REQUEST", "validation")
        images: list[dict] = []
        failures: list[LLMError] = []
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

                try:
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
                except ImageConversionError as exc:
                    failure = LLMError("INVALID_IMAGE", str(exc))
                    images.append(self._failed_image(record, failure))
                    failures.append(failure)
                except LLMError as exc:
                    # One unreadable image must not throw away the other
                    # images' results; the job fails only when every image
                    # failed.
                    images.append(self._failed_image(record, exc))
                    failures.append(exc)
                else:
                    text, description = parsed
                    images.append(
                        {
                            "file_id": record.id,
                            "filename": record.filename,
                            "text": text,
                            "description": description,
                            "error_code": None,
                            "error": None,
                        }
                    )
                self._store.advance(
                    job.id, READ_STAGE, 0.2 + 0.8 * position / len(file_ids)
                )

        if (
            self._job_is_running(job.id)
            and images
            and all(image["error_code"] for image in images)
        ):
            first = failures[0]
            raise LLMError(
                first.error_code,
                f"所有图片都读取失败（{len(images)} 张）：{first.detail}",
            )

        return {
            "source_job_id": source_job_id,
            "images": images,
            "material": build_material(images),
        }

    @staticmethod
    def _failed_image(record, failure: LLMError) -> dict:
        return {
            "file_id": record.id,
            "filename": record.filename,
            "text": "",
            "description": "",
            "error_code": failure.error_code,
            "error": failure.detail,
        }

"""Fake upstream model and page fetcher used by the HTTP tests (fully offline)."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import httpx

from brew.xhs.fetcher import (
    NETWORK_REASON_OTHER,
    FetchCause,
    FetchNetworkError,
    FetchResponse,
    FetchTimeout,
)

CLASSIFY_SYSTEM = "你只负责判断录音类型，回复必须是一个 JSON 对象。"
SUMMARY_SYSTEM = "你是中文录音整理助手，只输出 Markdown 摘要正文。"
PROBE_PROMPT = "ping"

_FAILURE_MODES = frozenset(
    {"400", "401", "403", "500", "transport", "non_json", "bad_shape", "blank"}
)


class FakeModel:
    """An ``httpx.MockTransport`` that records requests and can fail on demand.

    ``mode`` applies to classify/summary/vision calls; ``probe_mode`` only to
    the tiny ``/v1/health`` probe. Both accept ``ok`` or one of
    ``400``/``401``/``403``/``500``/``transport``/``non_json``/``bad_shape``/``blank``.

    ``vision_modes`` overrides the mode per vision call (consumed in order),
    so a test can fail one image and let the next ones succeed.
    """

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.type_reply = '{"type": "会议"}'
        self.summary_reply = "## 结论\n\n录音分页开始做了。"
        self.vision_reply = '{"text": "", "description": "fake image"}'
        # When non-empty, vision calls consume these replies in order, then
        # fall back to ``vision_reply`` once the list is exhausted.
        self.vision_replies: list[str] = []
        # When non-empty, vision calls consume these modes in order, then fall
        # back to ``vision_mode`` / ``mode``.
        self.vision_modes: list[str] = []
        self.mode = "ok"
        self.probe_mode = "ok"
        self.classify_mode: str | None = None
        self.summary_mode: str | None = None
        self.vision_mode: str | None = None
        # Tests may clear this gate to hold a request inside the worker.
        self.gate = threading.Event()
        self.gate.set()
        self.transport = httpx.MockTransport(self._handle)

    # -- transport -----------------------------------------------------
    @staticmethod
    def _is_probe(body: dict) -> bool:
        messages = body.get("messages") or []
        if not messages:
            return False
        last = messages[-1].get("content")
        return last == PROBE_PROMPT

    @staticmethod
    def _system(body: dict) -> str:
        for message in body.get("messages") or []:
            if message.get("role") == "system":
                return message.get("content") or ""
        return ""

    @staticmethod
    def _last(body: dict):
        messages = body.get("messages") or []
        return messages[-1].get("content") if messages else None

    def _category(self, body: dict) -> str:
        if self._is_probe(body):
            return "probe"
        last = self._last(body)
        if isinstance(last, list):
            return "vision"
        system = self._system(body)
        if system == CLASSIFY_SYSTEM:
            return "classify"
        if system == SUMMARY_SYSTEM:
            return "summary"
        return "other"

    def _mode_for(self, category: str) -> str:
        if category == "probe":
            return self.probe_mode
        if category == "classify" and self.classify_mode:
            return self.classify_mode
        if category == "summary" and self.summary_mode:
            return self.summary_mode
        if category == "vision" and self.vision_mode:
            return self.vision_mode
        return self.mode

    @staticmethod
    def _failure(mode: str) -> httpx.Response:
        if mode == "transport":
            raise httpx.ConnectError("fake connection refused")
        if mode in {"400", "401", "403", "500"}:
            return httpx.Response(
                int(mode), json={"error": {"message": "fake upstream error"}}
            )
        if mode == "non_json":
            return httpx.Response(200, text="<html>this is not json</html>")
        if mode == "bad_shape":
            return httpx.Response(200, json={"choices": []})
        if mode == "blank":
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "   "}}]}
            )
        raise AssertionError(f"unknown fake mode: {mode}")

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        self.requests.append(
            {
                "url": str(request.url),
                "headers": dict(request.headers),
                "json": body,
            }
        )
        category = self._category(body)
        mode = self._mode_for(category)
        if category == "vision" and self.vision_modes:
            mode = self.vision_modes.pop(0)
        if mode in _FAILURE_MODES:
            return self._failure(mode)

        if category != "probe":
            assert self.gate.wait(10), "fake model gate was never released"
        if category == "probe":
            content = "pong"
        elif category == "classify":
            content = self.type_reply
        elif category == "vision":
            if self.vision_replies:
                content = self.vision_replies.pop(0)
            else:
                content = self.vision_reply
        else:
            content = self.summary_reply
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": content}}]},
        )

    # -- inspection ----------------------------------------------------
    def reset(self) -> None:
        self.requests.clear()

    @property
    def calls(self) -> list[dict]:
        return list(self.requests)

    @property
    def prompts(self) -> list[str]:
        prompts = []
        for call in self.requests:
            category = self._category(call["json"])
            if category in {"classify", "summary"}:
                prompts.append(self._last(call["json"]))
        return prompts

    @property
    def classify_prompts(self) -> list[str]:
        return [
            self._last(call["json"])
            for call in self.requests
            if self._category(call["json"]) == "classify"
        ]

    @property
    def summary_prompts(self) -> list[str]:
        return [
            self._last(call["json"])
            for call in self.requests
            if self._category(call["json"]) == "summary"
        ]

    @property
    def vision_requests(self) -> list[dict]:
        return [
            call for call in self.requests if self._category(call["json"]) == "vision"
        ]

    @property
    def vision_prompts(self) -> list[str]:
        prompts = []
        for call in self.vision_requests:
            content = self._last(call["json"])
            prompts.append(content[0].get("text") if content else None)
        return prompts

    @property
    def probe_requests(self) -> list[dict]:
        return [call for call in self.requests if self._category(call["json"]) == "probe"]


class FakeFetcher:
    """An offline ``Fetcher``: URL -> canned page, recording every call.

    ``mode`` can be ``ok``, ``timeout`` or ``network``; failures are raised
    before the page lookup and still recorded, so tests can assert that the
    resolver never retries. ``status_code`` lets a test simulate an HTTP error.

    ``set_cookie`` simulates the response's ``Set-Cookie`` headers, and
    ``add_next_page`` queues a different response for the next request to the
    same URL (for example a login wall that goes away once a cookie is sent);
    the last queued response repeats.
    """

    def __init__(self) -> None:
        self.pages: dict[str, list[tuple[str, str, dict[str, str]]]] = {}
        self.binary: dict[str, tuple[bytes, str | None]] = {}
        self.calls: list[dict] = []
        self.mode = "ok"
        self.byte_mode: str | None = None
        self.fail_bytes: dict[str, str] = {}
        self.status_code = 200
        self.delay = 0.0
        self._page_cursor: dict[str, int] = {}
        self.active_bytes = 0
        self.max_active_bytes = 0
        # One-shot page modes consumed per page fetch, then ``mode`` applies.
        self.page_modes: list[str] = []
        # Number of times the client asked for a fresh transport session.
        self.resets = 0
        # The curl cause reported by simulated timeout/network failures.
        self.failure_cause: FetchCause | None = None
        # The coarse public reason carried by simulated network failures.
        self.network_reason = NETWORK_REASON_OTHER

    def add_page(
        self,
        url: str,
        html: str,
        *,
        final_url: str | None = None,
        set_cookie: dict[str, str] | None = None,
    ) -> None:
        self.pages[url] = [(final_url or url, html, dict(set_cookie or {}))]
        self._page_cursor.pop(url, None)

    def add_next_page(
        self,
        url: str,
        html: str,
        *,
        final_url: str | None = None,
        set_cookie: dict[str, str] | None = None,
    ) -> None:
        self.pages.setdefault(url, []).append(
            (final_url or url, html, dict(set_cookie or {}))
        )

    def add_bytes(
        self, url: str, payload: bytes, *, content_type: str | None = None
    ) -> None:
        self.binary[url] = (payload, content_type)

    def _record(self, url: str, cookie: str | None, kind: str) -> None:
        self.calls.append(
            {
                "url": url,
                "cookie": cookie,
                "kind": kind,
                "time": time.monotonic(),
            }
        )

    def _raise_if_failing(self, mode: str | None = None) -> None:
        mode = mode or self.mode
        if mode == "timeout":
            raise FetchTimeout("fake timeout", cause=self.failure_cause)
        if mode in {"network", "network_error"}:
            raise FetchNetworkError(
                "fake network error",
                reason=self.network_reason,
                cause=self.failure_cause,
            )

    async def fetch(self, url: str, *, cookie: str | None = None) -> FetchResponse:
        self._record(url, cookie, "page")
        if self.delay:
            await asyncio.sleep(self.delay)
        mode = self.page_modes.pop(0) if self.page_modes else self.mode
        self._raise_if_failing(mode)
        if url not in self.pages:
            raise AssertionError(f"unexpected page fetch: {url}")
        responses = self.pages[url]
        index = min(self._page_cursor.get(url, 0), len(responses) - 1)
        self._page_cursor[url] = index + 1
        final_url, html, cookies = responses[index]
        return FetchResponse(
            url=final_url,
            status_code=self.status_code,
            text=html,
            cookies=dict(cookies),
            content_type="text/html; charset=utf-8",
        )

    async def reset_session(self) -> None:
        self.resets += 1

    async def fetch_bytes(
        self, url: str, *, cookie: str | None = None
    ) -> tuple[bytes, str | None]:
        self._record(url, cookie, "bytes")
        self.active_bytes += 1
        self.max_active_bytes = max(self.max_active_bytes, self.active_bytes)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            mode = self.fail_bytes.get(url) or self.byte_mode
            self._raise_if_failing(mode)
            if url not in self.binary:
                raise AssertionError(f"unexpected byte fetch: {url}")
            return self.binary[url]
        finally:
            self.active_bytes -= 1

    @property
    def page_calls(self) -> list[dict]:
        return [call for call in self.calls if call["kind"] == "page"]

    @property
    def byte_calls(self) -> list[dict]:
        return [call for call in self.calls if call["kind"] == "bytes"]

    @property
    def times(self) -> list[float]:
        return [call["time"] for call in self.calls]

    def reset(self) -> None:
        self.calls.clear()
        self._page_cursor.clear()

"""Regression: the real fetcher must not share one session across event loops.

`/v1/resolve` runs on uvicorn's loop, while each worker job runs through its
own `asyncio.run` loop. A cached curl_cffi session created on one loop fails
with "got Future attached to a different loop" when reused on another.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from brew.xhs.fetcher import CurlCffiFetcher


def _fetcher() -> CurlCffiFetcher:
    return CurlCffiFetcher(SimpleNamespace(http_timeout=5.0))


def test_session_is_recreated_when_the_event_loop_changes() -> None:
    fetcher = _fetcher()
    sessions: list[object] = []

    async def grab() -> None:
        sessions.append(fetcher._get_session())
        await fetcher.aclose()

    asyncio.run(grab())
    asyncio.run(grab())

    assert len(sessions) == 2
    assert sessions[0] is not sessions[1]


def test_session_is_reused_within_one_event_loop() -> None:
    fetcher = _fetcher()

    async def grab() -> None:
        first = fetcher._get_session()
        second = fetcher._get_session()
        assert first is second
        await fetcher.aclose()

    asyncio.run(grab())


def test_reset_session_closes_the_current_session_and_starts_fresh() -> None:
    fetcher = _fetcher()

    async def run() -> None:
        first = fetcher._get_session()
        await fetcher.reset_session()
        assert first._closed is True
        second = fetcher._get_session()
        assert second is not first
        await fetcher.aclose()

    asyncio.run(run())

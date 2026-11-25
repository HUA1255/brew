"""Delete collected files that home never picked up.

Runs once at startup and then every ``settings.retention_interval`` seconds.
Only files whose job is already terminal are eligible; a job that is queued
or running keeps its files regardless of age. Tests inject ``clock`` so the
cutoff moves without sleeping.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from brew.store import FileStore

logger = logging.getLogger("brew.retention")


def cleanup_once(
    file_store: FileStore,
    retention_days: int,
    clock: Callable[[], datetime],
) -> int:
    cutoff = clock() - timedelta(days=retention_days)
    removed = file_store.expired(cutoff)
    for record in removed:
        file_store.delete_by_id(record.id)
        if record.stored_path:
            path = Path(record.stored_path)
            path.unlink(missing_ok=True)
            try:
                path.parent.rmdir()
            except OSError:
                pass
    if removed:
        logger.info("cleaned up %s expired file(s)", len(removed))
    return len(removed)


async def retention_loop(
    file_store: FileStore,
    retention_days: int,
    interval: float,
    clock: Callable[[], datetime],
) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            cleanup_once(file_store, retention_days, clock)
        except Exception:  # pragma: no cover - keep the loop alive
            logger.exception("retention pass failed")

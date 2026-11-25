"""Unfinished jobs resume after an app restart (same data directory)."""

from __future__ import annotations

from helpers import AUTH, wait_terminal
from brew.store import JobStore

TRANSCRIPT = "说话人 1：重启后继续。"


def _request() -> dict:
    return {
        "kind": "summary",
        "materials": [{"kind": "transcript", "content": TRANSCRIPT}],
        "type": "会议",
        "background": None,
    }


def test_queued_job_runs_after_restart(settings, fake_model, start):
    store = JobStore(settings.db_path)
    job = store.create("summary", _request())
    store.close()

    with start() as client:
        job_body = wait_terminal(client, job.id)
        result = client.get(f"/v1/jobs/{job.id}/result", headers=AUTH).json()

    assert job_body["status"] == "succeeded"
    assert result["result"]["type"] == "会议"
    assert result["result"]["markdown"] == fake_model.summary_reply


def test_running_job_is_requeued_after_restart(settings, fake_model, start):
    store = JobStore(settings.db_path)
    job = store.create("summary", _request())
    assert store.mark_running(job.id, "classify", 0.2)
    store.close()

    with start() as client:
        job_body = wait_terminal(client, job.id)
        result = client.get(f"/v1/jobs/{job.id}/result", headers=AUTH).json()

    assert job_body["status"] == "succeeded"
    assert job_body["stage"] == "done"
    assert result["result"]["markdown"] == fake_model.summary_reply

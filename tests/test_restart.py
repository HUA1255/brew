"""Unfinished jobs resume after an app restart (same data directory)."""

from __future__ import annotations

import time
from dataclasses import replace

from helpers import AUTH, material, submit, wait_for, wait_terminal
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


def test_restart_requeues_running_and_queued_jobs(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        running_id = submit(
            client, [material("transcript", "运行中")], job_type="会议"
        ).json()["id"]
        wait_for(client, running_id, lambda job: job["status"] == "running")
        queued_id = submit(
            client, [material("transcript", "排队中")], job_type="会议"
        ).json()["id"]
        assert (
            client.get(f"/v1/jobs/{queued_id}", headers=AUTH).json()["status"]
            == "queued"
        )

        shutdown_started = time.monotonic()

    # A held model call must not keep shutdown waiting forever.
    assert time.monotonic() - shutdown_started < 2.0

    fake_model.gate.set()
    with start() as client:
        first = wait_terminal(client, running_id)
        second = wait_terminal(client, queued_id)
        unfinished = client.get("/v1/jobs?status=running", headers=AUTH).json()

    assert first["status"] == "succeeded"
    assert second["status"] == "succeeded"
    assert unfinished == {"items": [], "total": 0}


def test_hung_worker_cannot_write_terminal_after_shutdown(
    settings, start, fake_model
):
    fake_model.summary_reply = "OLD"
    fake_model.gate.clear()
    with start() as client:
        job_id = submit(
            client, [material("transcript", "关机时还卡着")], job_type="会议"
        ).json()["id"]
        wait_for(client, job_id, lambda job: job["status"] == "running")

        shutdown_started = time.monotonic()

    assert time.monotonic() - shutdown_started < 2.0

    # Let the abandoned worker finish its in-flight call; it must not publish
    # a terminal state over the closed store.
    fake_model.gate.set()
    time.sleep(0.2)
    probe = JobStore(settings.db_path)
    try:
        stored = probe.get(job_id)
        assert stored is not None
        assert stored.status == "running"
        assert stored.result is None
    finally:
        probe.close()

    fake_model.summary_reply = "NEW"
    with start() as client:
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    assert job["stage"] == "done"
    assert result["result"]["markdown"] == "NEW"


def test_restart_without_key_blocks_queued_work(settings, fake_model, start):
    store = JobStore(settings.db_path)
    job = store.create("summary", _request())
    store.close()

    with start(app_settings=replace(settings, opencode_api_key="")) as client:
        result = wait_terminal(client, job.id)
    assert result["status"] == "failed"
    assert result["error_code"] == "MODEL_NOT_CONFIGURED"
    assert not result["retryable"]
    assert not fake_model.requests


def test_retry_after_key_removed_preserves_failure(settings, fake_model, start):
    fake_model.mode = "500"
    with start() as client:
        job_id = submit(client, [material("text", TRANSCRIPT)]).json()["id"]
        failed = wait_terminal(client, job_id)
        assert failed["retryable"]

    fake_model.reset()
    path = f"/v1/jobs/{job_id}"
    with start(app_settings=replace(settings, opencode_api_key="")) as client:
        response = client.post(path + "/retry", headers=AUTH)
        assert response.status_code == 503
        assert response.json()["error_code"] == "MODEL_NOT_CONFIGURED"
        assert client.get(path, headers=AUTH).json() == failed
    assert not fake_model.requests

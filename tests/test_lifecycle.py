"""Job lifecycle over HTTP: failure retryability, retry and cancel."""

from __future__ import annotations

import pytest

from helpers import (
    AUTH,
    UNKNOWN_JOB_ID,
    material,
    submit,
    wait_for,
    wait_terminal,
)

TRANSCRIPT = "说话人 1：生命周期测试。"


def _submit(client, content: str = TRANSCRIPT) -> str:
    return submit(
        client, [material("transcript", content)], job_type="会议"
    ).json()["id"]


def _assert_cancelled(body: dict) -> None:
    assert body["status"] == "cancelled"
    assert body["stage"] == "cancelled"
    assert body["progress"] == 1.0
    assert body["error"] is None
    assert body["error_code"] == "TASK_CANCELLED"
    assert body["retryable"] is False
    assert body["completed_at"] is not None


@pytest.mark.parametrize(
    "mode,error_code",
    [
        ("transport", "MODEL_UNREACHABLE"),
        ("401", "MODEL_UNAUTHORIZED"),
        ("500", "MODEL_UPSTREAM_ERROR"),
        ("non_json", "MODEL_BAD_RESPONSE"),
    ],
)
def test_retry_failed_retryable_job_succeeds_after_model_recovers(
    start, fake_model, mode, error_code
):
    with start() as client:
        fake_model.mode = mode
        job_id = _submit(client)
        failed = wait_terminal(client, job_id)
        created_at = failed["created_at"]

        assert failed["status"] == "failed"
        assert failed["error_code"] == error_code
        assert failed["retryable"] is True
        assert failed["completed_at"] is not None

        fake_model.mode = "ok"
        response = client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH)

        assert response.status_code == 200
        body = response.json()
        assert body["id"] == job_id
        assert body["status"] == "queued"
        assert body["stage"] == "queued"
        assert body["progress"] == 0.0
        assert body["error"] is None
        assert body["error_code"] is None
        assert body["retryable"] is False
        assert body["completed_at"] is None
        assert body["created_at"] == created_at

        succeeded = wait_terminal(client, job_id)
        assert succeeded["status"] == "succeeded"
        assert succeeded["stage"] == "done"
        assert succeeded["retryable"] is False

        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)
        assert result.status_code == 200
        assert result.json()["result"]["markdown"] == fake_model.summary_reply


def test_retry_unknown_job_is_404(start):
    with start() as client:
        response = client.post(
            f"/v1/jobs/{UNKNOWN_JOB_ID}/retry", headers=AUTH
        )

    assert response.status_code == 404
    assert response.json() == {
        "detail": "任务不存在",
        "error_code": "JOB_NOT_FOUND",
        "stage": "retry",
    }


def test_retry_rejects_non_retryable_states(start, fake_model):
    with start() as client:
        succeeded_id = _submit(client, "已经成功的任务")
        wait_terminal(client, succeeded_id)
        response = client.post(
            f"/v1/jobs/{succeeded_id}/retry", headers=AUTH
        )
        assert response.status_code == 409
        assert response.json() == {
            "detail": "只有失败且可重试的任务才能重试",
            "error_code": "JOB_NOT_RETRYABLE",
            "stage": "retry",
        }

        fake_model.gate.clear()
        held_id = _submit(client, "占住 worker 的任务")
        wait_for(client, held_id, lambda job: job["status"] == "running")
        queued_id = _submit(client, "排队中的任务")
        assert client.get(f"/v1/jobs/{queued_id}", headers=AUTH).json()[
            "status"
        ] == "queued"

        response = client.post(f"/v1/jobs/{queued_id}/retry", headers=AUTH)
        assert response.status_code == 409
        assert response.json()["error_code"] == "JOB_NOT_RETRYABLE"
        assert response.json()["stage"] == "retry"

        cancelled = client.post(
            f"/v1/jobs/{queued_id}/cancel", headers=AUTH
        )
        assert cancelled.status_code == 200
        response = client.post(
            f"/v1/jobs/{queued_id}/retry", headers=AUTH
        )
        assert response.status_code == 409
        assert response.json()["error_code"] == "JOB_NOT_RETRYABLE"
        assert response.json()["stage"] == "retry"

        fake_model.gate.set()
        assert wait_terminal(client, held_id)["status"] == "succeeded"
        assert (
            client.get(f"/v1/jobs/{queued_id}", headers=AUTH).json()["status"]
            == "cancelled"
        )


def test_cancel_queued_job_returns_cancelled_and_never_runs(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        held_id = _submit(client, "占住 worker 的任务")
        wait_for(client, held_id, lambda job: job["status"] == "running")
        queued_id = _submit(client, "取消后不应被执行的任务")

        response = client.post(f"/v1/jobs/{queued_id}/cancel", headers=AUTH)

        assert response.status_code == 200
        body = response.json()
        assert body["id"] == queued_id
        _assert_cancelled(body)

        fake_model.gate.set()
        assert wait_terminal(client, held_id)["status"] == "succeeded"
        sentinel_id = _submit(client, "哨兵任务")
        assert wait_terminal(client, sentinel_id)["status"] == "succeeded"

        cancelled = client.get(f"/v1/jobs/{queued_id}", headers=AUTH).json()
        _assert_cancelled(cancelled)

        result = client.get(f"/v1/jobs/{queued_id}/result", headers=AUTH)
        assert result.status_code == 409
        assert result.json()["error_code"] == "JOB_NOT_SUCCEEDED"

        # Only the held job and the sentinel reached the model.
        assert len(fake_model.summary_prompts) == 2


def test_cancel_running_job_wins_over_late_model_success(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        job_id = _submit(client, "运行中的任务")
        wait_for(client, job_id, lambda job: job["status"] == "running")

        response = client.post(f"/v1/jobs/{job_id}/cancel", headers=AUTH)

        assert response.status_code == 200
        _assert_cancelled(response.json())

        # The in-flight model call still succeeds, but it must not win.
        fake_model.gate.set()
        sentinel_id = _submit(client, "哨兵任务")
        assert wait_terminal(client, sentinel_id)["status"] == "succeeded"

        job = client.get(f"/v1/jobs/{job_id}", headers=AUTH).json()
        _assert_cancelled(job)

        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)
        assert result.status_code == 409
        assert result.json()["error_code"] == "JOB_NOT_SUCCEEDED"


def test_cancel_unknown_job_is_404(start):
    with start() as client:
        response = client.post(
            f"/v1/jobs/{UNKNOWN_JOB_ID}/cancel", headers=AUTH
        )

    assert response.status_code == 404
    assert response.json() == {
        "detail": "任务不存在",
        "error_code": "JOB_NOT_FOUND",
        "stage": "cancel",
    }


def test_cancel_rejects_terminal_states_and_double_cancel(start, fake_model):
    with start() as client:
        succeeded_id = _submit(client, "成功任务")
        wait_terminal(client, succeeded_id)

        response = client.post(
            f"/v1/jobs/{succeeded_id}/cancel", headers=AUTH
        )
        assert response.status_code == 409
        assert response.json() == {
            "detail": "只有排队中或运行中的任务可以取消",
            "error_code": "JOB_NOT_CANCELLABLE",
            "stage": "cancel",
        }

        fake_model.mode = "500"
        failed_id = _submit(client, "失败任务")
        wait_terminal(client, failed_id)
        fake_model.mode = "ok"

        response = client.post(f"/v1/jobs/{failed_id}/cancel", headers=AUTH)
        assert response.status_code == 409
        assert response.json()["error_code"] == "JOB_NOT_CANCELLABLE"
        assert response.json()["stage"] == "cancel"

        # Hold the worker so the next job stays queued and can be cancelled.
        fake_model.gate.clear()
        held_id = _submit(client, "占住 worker 的任务")
        wait_for(client, held_id, lambda job: job["status"] == "running")
        queued_id = _submit(client, "稍后取消")
        first = client.post(f"/v1/jobs/{queued_id}/cancel", headers=AUTH)
        assert first.status_code == 200
        second = client.post(f"/v1/jobs/{queued_id}/cancel", headers=AUTH)
        assert second.status_code == 409
        assert second.json()["error_code"] == "JOB_NOT_CANCELLABLE"
        assert second.json()["stage"] == "cancel"

        fake_model.gate.set()
        assert wait_terminal(client, held_id)["status"] == "succeeded"

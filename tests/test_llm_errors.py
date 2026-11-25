"""Model failures map to the MODEL_* codes and all are retryable."""

from __future__ import annotations

import pytest

from helpers import AUTH, material, submit, wait_terminal

TRANSCRIPT = "说话人 1：测试。"


@pytest.mark.parametrize(
    "mode,error_code",
    [
        ("401", "MODEL_UNAUTHORIZED"),
        ("403", "MODEL_UNAUTHORIZED"),
        ("500", "MODEL_UPSTREAM_ERROR"),
        ("transport", "MODEL_UNREACHABLE"),
        ("non_json", "MODEL_BAD_RESPONSE"),
        ("bad_shape", "MODEL_BAD_RESPONSE"),
        ("blank", "MODEL_BAD_RESPONSE"),
    ],
)
def test_model_failure_fails_job_with_error_code(start, fake_model, mode, error_code):
    fake_model.mode = mode
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)

    assert job["status"] == "failed"
    assert job["stage"] == "failed"
    assert job["progress"] == 1.0
    assert job["error_code"] == error_code
    assert job["error"]
    assert job["retryable"] is True
    assert job["completed_at"] is not None

    assert result.status_code == 409
    assert result.json()["error_code"] == "JOB_NOT_SUCCEEDED"


def test_summary_phase_failure_fails_job(start, fake_model):
    fake_model.summary_mode = "500"
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "failed"
    assert job["error_code"] == "MODEL_UPSTREAM_ERROR"
    assert job["retryable"] is True
    assert len(fake_model.classify_prompts) == 1
    assert len(fake_model.summary_prompts) == 1


@pytest.mark.parametrize(
    "mode,error_code",
    [
        ("401", "MODEL_UNAUTHORIZED"),
        ("403", "MODEL_UNAUTHORIZED"),
        ("500", "MODEL_UPSTREAM_ERROR"),
        ("transport", "MODEL_UNREACHABLE"),
        ("non_json", "MODEL_BAD_RESPONSE"),
        ("bad_shape", "MODEL_BAD_RESPONSE"),
        ("blank", "MODEL_BAD_RESPONSE"),
    ],
)
def test_explicit_type_failure_keeps_model_error_codes(
    start, fake_model, mode, error_code
):
    fake_model.mode = mode
    with start() as client:
        job_id = submit(
            client, [material("transcript", TRANSCRIPT)], job_type="视频"
        ).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "failed"
    assert job["error_code"] == error_code
    assert job["error"]
    assert job["retryable"] is True
    assert fake_model.classify_prompts == []


def test_explicit_type_never_calls_a_failing_classifier(start, fake_model):
    fake_model.classify_mode = "500"
    with start() as client:
        job_id = submit(
            client, [material("transcript", TRANSCRIPT)], job_type="课程讲座"
        ).json()["id"]
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    assert result["result"]["type"] == "课程讲座"
    assert fake_model.classify_prompts == []
    assert len(fake_model.summary_prompts) == 1


def test_malformed_2xx_summary_is_bad_response_not_internal_error(start, fake_model):
    fake_model.summary_mode = "bad_shape"
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "failed"
    assert job["error_code"] == "MODEL_BAD_RESPONSE"
    assert job["retryable"] is True


def test_non_json_2xx_reply_is_bad_response(start, fake_model):
    fake_model.mode = "non_json"
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["error_code"] == "MODEL_BAD_RESPONSE"

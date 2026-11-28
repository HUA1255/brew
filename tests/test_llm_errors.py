"""Model failures map to the MODEL_* codes and all are retryable."""

from __future__ import annotations

import logging

import pytest

from helpers import AUTH, material, submit, wait_terminal

TRANSCRIPT = "说话人 1：测试。"


@pytest.mark.parametrize(
    "mode,error_code",
    [
        ("400", "MODEL_UPSTREAM_ERROR"),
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


def test_unauthorized_detail_points_at_the_brew_settings_key(start, fake_model):
    fake_model.mode = "401"
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["error_code"] == "MODEL_UNAUTHORIZED"
    assert "BREW_OPENCODE_API_KEY" in job["error"]
    assert "HOME_OPENCODE_API_KEY" not in job["error"]


def test_upstream_error_body_is_logged_and_quoted_in_the_detail(
    start, fake_model, caplog
):
    fake_model.mode = "400"
    with caplog.at_level(logging.WARNING, logger="brew.llm"):
        with start() as client:
            job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
            job = wait_terminal(client, job_id)

    assert job["error_code"] == "MODEL_UPSTREAM_ERROR"
    assert "fake upstream error" in job["error"]
    assert "fake upstream error" in caplog.text
    assert "go-key-1" not in caplog.text


@pytest.mark.parametrize("mode", ["500", "non_json", "bad_shape", "blank"])
def test_summary_failure_detail_names_the_summary_purpose(start, fake_model, mode):
    fake_model.mode = mode
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "failed"
    assert "摘要失败" in job["error"]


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

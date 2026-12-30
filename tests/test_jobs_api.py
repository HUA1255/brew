"""Job API: create, inspect, list, result, delete, validation."""

from __future__ import annotations

import time
from dataclasses import replace

import pytest

from helpers import (
    AUTH,
    UNKNOWN_JOB_ID,
    material,
    submit,
    wait_for,
    wait_terminal,
)

TRANSCRIPT = "说话人 1：今天把录音分页做完了。\n说话人 2：下周继续。"


def test_create_job_returns_201_queued(start):
    with start() as client:
        response = submit(client, [material("transcript", TRANSCRIPT)])

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "id",
        "kind",
        "status",
        "stage",
        "progress",
        "error",
        "error_code",
        "retryable",
        "created_at",
        "updated_at",
        "completed_at",
    }
    assert body["kind"] == "summary"
    assert body["status"] == "queued"
    assert body["stage"] == "queued"
    assert body["progress"] == 0.0
    assert body["error"] is None
    assert body["error_code"] is None
    assert body["retryable"] is False
    assert body["completed_at"] is None
    assert body["created_at"].endswith("+00:00")
    assert body["updated_at"] == body["created_at"]


def test_get_job_by_id(start):
    with start() as client:
        created = submit(client, [material("transcript", TRANSCRIPT)]).json()
        response = client.get(f"/v1/jobs/{created['id']}", headers=AUTH)

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_unknown_job_returns_404(start):
    with start() as client:
        response = client.get(f"/v1/jobs/{UNKNOWN_JOB_ID}", headers=AUTH)

    assert response.status_code == 404
    assert response.json() == {
        "detail": "任务不存在",
        "error_code": "JOB_NOT_FOUND",
        "stage": "job",
    }


@pytest.mark.parametrize(
    "job_type,expected_stage,expected_progress",
    [(None, "classify", 0.2), ("会议", "summarize", 0.6)],
)
def test_running_job_reports_stage_and_progress(
    start, fake_model, job_type, expected_stage, expected_progress
):
    fake_model.gate.clear()
    with start() as client:
        job_id = submit(
            client, [material("transcript", TRANSCRIPT)], job_type=job_type
        ).json()["id"]
        job = wait_for(client, job_id, lambda item: item["status"] == "running")
        assert job["stage"] == expected_stage
        assert job["progress"] == expected_progress
        fake_model.gate.set()
        assert wait_terminal(client, job_id)["status"] == "succeeded"


def test_result_is_409_until_job_succeeds(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        wait_for(client, job_id, lambda job: job["status"] == "running")
        response = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)

        assert response.status_code == 409
        assert response.json() == {
            "detail": "任务尚未成功完成",
            "error_code": "JOB_NOT_SUCCEEDED",
            "stage": "result",
        }

        fake_model.gate.set()
        assert wait_terminal(client, job_id)["status"] == "succeeded"


def test_result_of_unknown_job_returns_404(start):
    with start() as client:
        response = client.get(f"/v1/jobs/{UNKNOWN_JOB_ID}/result", headers=AUTH)

    assert response.status_code == 404
    assert response.json()["error_code"] == "JOB_NOT_FOUND"
    assert response.json()["stage"] == "result"


def test_delete_active_job_is_409_then_terminal_delete_is_204(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        job_id = submit(client, [material("transcript", TRANSCRIPT)]).json()["id"]
        wait_for(client, job_id, lambda job: job["status"] == "running")

        response = client.delete(f"/v1/jobs/{job_id}", headers=AUTH)
        assert response.status_code == 409
        assert response.json() == {
            "detail": "任务仍在进行中",
            "error_code": "JOB_ACTIVE",
            "stage": "delete",
        }

        fake_model.gate.set()
        wait_terminal(client, job_id)

        response = client.delete(f"/v1/jobs/{job_id}", headers=AUTH)
        assert response.status_code == 204
        assert response.content == b""

        assert client.get(f"/v1/jobs/{job_id}", headers=AUTH).status_code == 404
        again = client.delete(f"/v1/jobs/{job_id}", headers=AUTH)
        assert again.status_code == 404
        assert again.json()["stage"] == "delete"


def test_list_jobs_orders_by_creation_and_filters(start, fake_model):
    with start() as client:
        first = submit(
            client, [material("transcript", "第一份")], job_type="会议"
        ).json()["id"]
        wait_terminal(client, first)
        time.sleep(0.01)
        second = submit(
            client, [material("transcript", "第二份")], job_type="课程讲座"
        ).json()["id"]
        wait_terminal(client, second)

        response = client.get("/v1/jobs", headers=AUTH)
        body = response.json()
        assert body["total"] == 2
        assert [item["id"] for item in body["items"]] == [first, second]

        filtered = client.get("/v1/jobs?status=succeeded", headers=AUTH).json()
        assert filtered["total"] == 2

        empty = client.get("/v1/jobs?status=failed", headers=AUTH).json()
        assert empty == {"items": [], "total": 0}

        by_kind = client.get("/v1/jobs?kind=summary", headers=AUTH).json()
        assert by_kind["total"] == 2

        paged = client.get("/v1/jobs?limit=1&offset=1", headers=AUTH).json()
        assert paged["total"] == 2
        assert [item["id"] for item in paged["items"]] == [second]


def test_list_rejects_unknown_kind_filter(start):
    with start() as client:
        response = client.get("/v1/jobs?kind=bogus", headers=AUTH)

    assert response.status_code == 400
    assert response.json() == {
        "detail": "不支持的任务类型：bogus",
        "error_code": "UNSUPPORTED_KIND",
        "stage": "job",
    }


def test_unknown_job_kind_is_400(start):
    with start() as client:
        response = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={"kind": "bogus", "url": "https://example.com"},
        )

    assert response.status_code == 400
    assert response.json() == {
        "detail": "不支持的任务类型：bogus",
        "error_code": "UNSUPPORTED_KIND",
        "stage": "job",
    }


def _assert_invalid_request(response):
    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"detail", "error_code", "stage"}
    assert body["error_code"] == "INVALID_REQUEST"
    assert body["stage"] == "validation"
    assert isinstance(body["detail"], str) and body["detail"]


def test_summary_without_materials_is_422(start):
    with start() as client:
        response = client.post("/v1/jobs", headers=AUTH, json={"kind": "summary"})
    _assert_invalid_request(response)


def test_summary_with_empty_materials_is_422(start):
    with start() as client:
        response = submit(client, [])
    _assert_invalid_request(response)


@pytest.mark.parametrize("content", ["", "   ", "\n\t "])
def test_empty_or_blank_material_content_is_422(start, content):
    with start() as client:
        response = submit(client, [material("transcript", content)])
    _assert_invalid_request(response)


def test_unknown_material_kind_is_422(start):
    with start() as client:
        response = submit(client, [material("audio", "x")])
    _assert_invalid_request(response)


@pytest.mark.parametrize("job_type", ["播客", "", "video", "随笔", 123])
def test_invalid_summary_type_is_422_and_creates_no_job(start, fake_model, job_type):
    with start() as client:
        response = submit(
            client, [material("transcript", TRANSCRIPT)], job_type=job_type
        )
        jobs = client.get("/v1/jobs", headers=AUTH).json()

    _assert_invalid_request(response)
    assert jobs == {"items": [], "total": 0}
    assert fake_model.requests == []


@pytest.mark.parametrize(
    "background",
    [
        {"title": ""},
        {"title": "   "},
        {"author": ""},
        {"author": "\n\t"},
        {"title": "  ", "author": "有效作者"},
    ],
)
def test_empty_or_blank_background_field_is_422(start, background):
    with start() as client:
        response = submit(
            client,
            [material("transcript", TRANSCRIPT)],
            background=background,
        )
    _assert_invalid_request(response)


def test_background_rejects_extra_keys(start):
    with start() as client:
        response = submit(
            client,
            [material("transcript", TRANSCRIPT)],
            background={"title": "t", "url": "https://example.com"},
        )
    _assert_invalid_request(response)


def test_extra_top_level_keys_are_422(start):
    with start() as client:
        response = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={
                "kind": "summary",
                "materials": [material("transcript", TRANSCRIPT)],
                "model": "other",
            },
        )
    _assert_invalid_request(response)


def test_invalid_json_body_is_422(start):
    with start() as client:
        response = client.post(
            "/v1/jobs",
            headers={**AUTH, "Content-Type": "application/json"},
            content=b"{not json",
        )
    _assert_invalid_request(response)


def test_non_utf8_json_body_is_422(start):
    with start() as client:
        response = client.post(
            "/v1/jobs",
            headers={**AUTH, "Content-Type": "application/json"},
            content=b'{"kind":"summary","materials":[{"kind":"transcript","content":"\xff"}]}',
        )
    _assert_invalid_request(response)


def test_invalid_list_status_is_422(start):
    with start() as client:
        response = client.get("/v1/jobs?status=bogus", headers=AUTH)
    _assert_invalid_request(response)


def test_invalid_list_pagination_is_422(start):
    with start() as client:
        for query in ("limit=0", "limit=201", "offset=-1"):
            response = client.get(f"/v1/jobs?{query}", headers=AUTH)
            _assert_invalid_request(response)


@pytest.mark.parametrize(
    "payload, overrides",
    [
        (
            {"kind": "summary", "materials": [material("text", "example")]},
            {"summary_model": ""},
        ),
        ({"kind": "read_images", "source_job_id": "example"}, {"vision_model": ""}),
        ({"kind": "essay"}, {"opencode_api_key": "", "search_api_key": "example"}),
    ],
)
def test_missing_model_rejected_before_enqueue(
    start, settings, fake_model, payload, overrides
):
    with start(app_settings=replace(settings, **overrides)) as client:
        result = client.post("/v1/jobs", headers=AUTH, json=payload)
        assert result.status_code == 503
        assert result.json()["error_code"] == "MODEL_NOT_CONFIGURED"
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 0
    assert not fake_model.requests

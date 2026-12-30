"""``/v1/health`` behaviour: auth, status shape, model reachability."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from helpers import AUTH, TOKEN, material, submit, wait_for, wait_terminal

VERSION = "1.0.0"
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_health_requires_bearer_token(start):
    with start() as client:
        response = client.get("/v1/health")
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json() == {
            "detail": "Authorization: Bearer <TOKEN> is required",
            "error_code": "AUTH_REQUIRED",
            "stage": "auth",
        }

        response = client.get(
            "/v1/health", headers={"Authorization": "Bearer wrong-token"}
        )
        assert response.status_code == 401
        assert response.json()["error_code"] == "AUTH_INVALID_TOKEN"
        assert response.headers["www-authenticate"] == "Bearer"


def test_health_rejects_query_token_even_when_bearer_is_valid(start):
    with start() as client:
        response = client.get("/v1/health?token=" + TOKEN, headers=AUTH)
        assert response.status_code == 401
        assert response.json()["error_code"] == "AUTH_QUERY_TOKEN_REJECTED"
        assert response.headers["www-authenticate"] == "Bearer"


def test_health_reports_service_and_model_status(start, fake_model):
    with start() as client:
        response = client.get("/v1/health", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["search"] == {"configured": False, "provider": "tavily"}
    assert body["online"] is True
    assert body["ready"] is True
    assert body["version"] == VERSION
    assert body["commit"] is None
    assert body["model"]["text"] == {
        "model": "deepseek-v4.1-flash",
        "reachable": True,
    }
    assert body["model"]["vision"] == {
        "model": "qwen-vl-max",
        "configured": True,
    }
    assert body["queue"] == {"length": 0, "current_job_id": None}
    assert body["xiaohongshu"] == {"cookie": "absent"}

    # A real probe was made through the injected transport.
    assert len(fake_model.probe_requests) == 1
    probe = fake_model.probe_requests[0]
    assert probe["json"]["max_tokens"] == 32
    assert probe["json"]["temperature"] == 0.0
    assert probe["headers"]["authorization"] == "Bearer go-key-1"
    assert probe["headers"]["x-opencode-session"].startswith("brew-")


def test_health_returns_200_when_model_is_unreachable(start, fake_model):
    fake_model.probe_mode = "500"
    with start() as client:
        response = client.get("/v1/health", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["online"] is True
    assert body["model"]["text"]["reachable"] is False


def test_health_is_reachable_when_probe_content_is_empty(start, fake_model):
    """Reasoning models can spend a tiny budget entirely on reasoning tokens."""
    fake_model.probe_mode = "blank"
    with start() as client:
        response = client.get("/v1/health", headers=AUTH)

    assert response.status_code == 200
    assert response.json()["model"]["text"]["reachable"] is True


def test_health_probe_is_cached_for_thirty_seconds(start, fake_model):
    now = [T0]
    with start(clock=lambda: now[0]) as client:
        first = client.get("/v1/health", headers=AUTH)
        second = client.get("/v1/health", headers=AUTH)

        assert first.status_code == 200
        assert second.json()["model"]["text"]["reachable"] is True
        assert len(fake_model.probe_requests) == 1

        now[0] = T0 + timedelta(seconds=31)
        third = client.get("/v1/health", headers=AUTH)

    assert third.status_code == 200
    assert third.json()["model"]["text"]["reachable"] is True
    assert len(fake_model.probe_requests) == 2


def test_health_probe_failure_is_cached_too(start, fake_model):
    fake_model.probe_mode = "500"
    now = [T0]
    with start(clock=lambda: now[0]) as client:
        first = client.get("/v1/health", headers=AUTH)
        second = client.get("/v1/health", headers=AUTH)

        assert first.json()["model"]["text"]["reachable"] is False
        assert second.json()["model"]["text"]["reachable"] is False
        assert len(fake_model.probe_requests) == 1

        now[0] = T0 + timedelta(seconds=31)
        client.get("/v1/health", headers=AUTH)

    assert len(fake_model.probe_requests) == 2


def test_health_reports_commit_and_uploaded_cookie(start, settings):
    settings.cookie_file.parent.mkdir(parents=True, exist_ok=True)
    settings.cookie_file.write_text(
        "# source=uploaded\n# updated_at=2026-11-25T00:00:00+00:00\na1=secret\n",
        encoding="utf-8",
    )
    with start(app_settings=replace(settings, commit="abc1234")) as client:
        response = client.get("/v1/health", headers=AUTH)

    body = response.json()
    assert body["commit"] == "abc1234"
    assert body["xiaohongshu"] == {"cookie": "uploaded"}


def test_health_cookie_source_never_leaks_cookie_values(start, settings):
    settings.cookie_file.parent.mkdir(parents=True, exist_ok=True)
    settings.cookie_file.write_text(
        "# source=guest\na1=super-secret-cookie\n", encoding="utf-8"
    )
    with start() as client:
        response = client.get("/v1/health", headers=AUTH)

    assert "super-secret-cookie" not in response.text
    assert response.json()["xiaohongshu"] == {"cookie": "guest"}


def test_health_reports_current_job_and_queue_length(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        first = submit(
            client, [material("transcript", "第一份")], job_type="会议"
        ).json()["id"]
        wait_for(client, first, lambda job: job["status"] == "running")
        second = submit(
            client, [material("transcript", "第二份")], job_type="会议"
        ).json()["id"]

        health = client.get("/v1/health", headers=AUTH).json()
        assert health["queue"] == {"length": 1, "current_job_id": first}

        fake_model.gate.set()
        wait_terminal(client, first)
        wait_terminal(client, second)


@pytest.mark.parametrize(
    "overrides, text, vision",
    [
        ({"opencode_api_key": ""}, False, False),
        ({"opencode_api_key": "  "}, False, False),
        ({"summary_model": ""}, False, True),
        ({"vision_model": ""}, True, False),
    ],
)
def test_independent_model_health(start, settings, fake_model, overrides, text, vision):
    config = replace(settings, search_api_key="example", **overrides)
    with start(app_settings=config) as client:
        body = client.get("/v1/health", headers=AUTH).json()
    assert body["ready"] and body["search"]["configured"]
    assert len(fake_model.requests) == int(text)
    assert body["model"]["text"]["reachable"] is text
    assert body["model"]["vision"]["configured"] is vision

"""Offline API and restart tests for model and search restrictions."""

from dataclasses import replace

import httpx
import pytest

from helpers import AUTH, material, wait_terminal

OFFICIAL = "https://opencode.ai"
TEXT = "X-Brew-Summary-Model"
VISION = "X-Brew-Vision-Model"
SEARCH = "X-Brew-Search-Provider"
SUMMARY = {"kind": "summary", "materials": [material("text", "示例")]}


def test_advertise_only_safe_configured_destinations(start, settings, fake_model):
    configured = replace(
        settings, opencode_base=OFFICIAL,
        summary_model="Org/A:3.0_v1", search_api_key="example",
    )
    with start(app_settings=configured) as client:
        denied = client.get("/v1/capabilities")
        assert denied.status_code == 401
        assert all(name not in denied.headers for name in (TEXT, VISION, SEARCH))
        headers = client.get("/v1/capabilities", headers=AUTH).headers
        assert headers.get_list(TEXT) == ["Org/A:3.0_v1"]
        assert headers.get_list(VISION) == ["qwen-vl-max"]
        assert headers.get_list(SEARCH) == ["tavily"]
    assert not fake_model.requests


@pytest.mark.parametrize("overrides", [
    {"opencode_base": "https://opencode.ai.example.org"},
    {"opencode_api_key": ""},
    {"summary_model": "https://example.org", "vision_model": "a" * 129},
    {"summary_model": "go-key-1", "vision_model": "invalid name"},
    {"summary_model": "192.0.2.1", "vision_model": "localhost:1234"},
    {"summary_model": "example.org.:443/v1", "vision_model": "intranet:8080/v1"},
    {"summary_model": "example.org.", "vision_model": "192.0.2.1./v1"},
    {"summary_model": "example.xn--p1ai/v1", "vision_model": "2001:db8::1/v1"},
    {"summary_model": "Org/go-key-1", "vision_model": "Org/sk-example"},
])
def test_omit_unavailable_or_unsafe_model_headers(start, settings, overrides):
    configured = replace(settings, **({"opencode_base": OFFICIAL} | overrides))
    with start(app_settings=configured) as client:
        headers = client.get("/v1/capabilities", headers=AUTH).headers
        assert all(name not in headers for name in (TEXT, VISION, SEARCH))


@pytest.fixture
def ready(settings):
    return replace(settings, opencode_base=OFFICIAL, search_api_key="example")


def test_accept_namespaced_model_with_version_tag(start, ready):
    model = "Org/A:3.0_v1"
    with start(app_settings=replace(ready, summary_model=model)) as client:
        response = client.post("/v1/jobs", headers={**AUTH, TEXT: model}, json=SUMMARY)
        assert response.status_code == 201
        assert wait_terminal(client, response.json()["id"])["status"] == "succeeded"


@pytest.mark.parametrize("model", ["example.org.:443/v1", "intranet:8080/v1"])
def test_reject_address_as_model_condition(start, ready, fake_model, model):
    with start(app_settings=replace(ready, summary_model=model)) as client:
        response = client.post("/v1/jobs", headers={**AUTH, TEXT: model}, json=SUMMARY)
        assert response.status_code == 412
        assert model not in response.text
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 0
    assert not fake_model.requests


def test_reject_before_creating_jobs(start, ready, fake_model, fake_fetcher):
    valid = (TEXT, ready.summary_model)
    search = (SEARCH, "tavily")
    with start(app_settings=ready) as client:
        for body, conditions in [
            (SUMMARY, [(TEXT, "private-value")]),
            (SUMMARY, [(TEXT, ready.summary_model.upper())]),
            (SUMMARY, [valid, (TEXT.lower(), ready.summary_model)]),
            (SUMMARY, [(TEXT, "")]),
            (SUMMARY, [valid, search]),
            (SUMMARY, [(TEXT, ready.summary_model + ",other")]),
            ({"kind": "read_images", "source_job_id": "missing"}, [valid]),
            ({"kind": "collect", "url": "invalid"}, [valid]),
            ({"kind": "essay"}, [valid]),
            ({"kind": "essay"}, [search]),
            ({"kind": "essay"}, [valid, (SEARCH, "Tavily")]),
            ({"kind": "essay"}, [valid, search, search]),
        ]:
            response = client.post(
                "/v1/jobs", headers=[*AUTH.items(), *conditions], json=body,
            )
            assert response.status_code == 412
            assert "private-value" not in response.text
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 0
    assert not fake_model.requests and not fake_fetcher.calls
    with start() as client:
        rejected = client.post(
            "/v1/jobs", headers={**AUTH, TEXT: ready.summary_model}, json=SUMMARY
        )
        assert rejected.status_code == 412


@pytest.mark.parametrize("kind, changed", [
    ("summary", {"summary_model": "different"}),
    ("summary", {"opencode_base": "https://example.org"}),
    ("essay", {"search_provider": "unknown"}),
    ("essay", {"summary_model": "different"}),
    ("read_images", {"vision_model": "different"}),
])
def test_restart_checks_saved_conditions(
    start, ready, fake_model, fake_fetcher, kind, changed
):
    with start(app_settings=ready) as client:
        body = SUMMARY
        pins = {TEXT: ready.summary_model}
        if kind == "read_images":
            from test_read_images import collect_images

            source, _ = collect_images(client, fake_fetcher)
            body = {"kind": kind, "source_job_id": source["id"]}
            pins = {VISION: ready.vision_model}
        elif kind == "essay":
            pins[SEARCH] = "tavily"
            body = {"kind": kind}
        client.app.state.worker.stop()  # Leave the accepted job in the queue.
        response = client.post("/v1/jobs", headers={**AUTH, **pins}, json=body)
        assert response.status_code == 201
        assert response.json()["status"] == "queued"

    searches = []

    def reject_search(request):
        searches.append(request)
        return httpx.Response(503)

    with start(
        app_settings=replace(ready, **changed),
        search_transport=httpx.MockTransport(reject_search),
    ) as client:
        job = wait_terminal(client, response.json()["id"])
        assert job["status"] == "failed"
        assert job["error_code"] == "DESTINATION_MISMATCH"
        assert not job["retryable"]
    assert not fake_model.requests and not searches


@pytest.mark.parametrize("pin_on_create", [True, False])
def test_retry_cannot_replace_or_drop_pins(start, ready, fake_model, pin_on_create):
    headers = {**AUTH, TEXT: ready.summary_model}
    fake_model.mode = "500"
    with start(app_settings=ready) as client:
        created = client.post(
            "/v1/jobs", headers=headers if pin_on_create else AUTH, json=SUMMARY
        )
        job_id = created.json()["id"]
        path = f"/v1/jobs/{job_id}"
        failed = wait_terminal(client, job_id)
        assert failed["retryable"]
        for bad in (
            {**AUTH, VISION: ready.vision_model},
            [*headers.items(), (TEXT.lower(), ready.summary_model)],
            {**AUTH, TEXT: "other"},
        ):
            assert client.post(path + "/retry", headers=bad).status_code == 412
            assert client.get(path, headers=AUTH).json() == failed
        response = client.post(path + "/retry", headers=AUTH if pin_on_create else headers)
        assert response.status_code == 200
        failed = wait_terminal(client, job_id)
        assert failed["retryable"]

    fake_model.reset()
    fake_model.mode = "ok"
    with start() as client:  # Same model name, different gateway.
        assert client.post(path + "/retry", headers=headers).status_code == 412
        assert client.get(path, headers=AUTH).json() == failed
    with start(app_settings=replace(ready, summary_model="other")) as client:
        for supplied in (AUTH, headers, {**AUTH, TEXT: "other"}):
            assert client.post(path + "/retry", headers=supplied).status_code == 412
            assert client.get(path, headers=AUTH).json() == failed
    assert not fake_model.requests

    with start(app_settings=ready) as client:
        assert client.post(path + "/retry", headers=AUTH).status_code == 200
        assert wait_terminal(client, job_id)["status"] == "succeeded"


def test_upgrade_preserves_unrestricted_request_data(start, settings):
    import json
    import sqlite3

    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.db_path)
    try:
        db.execute("""
            CREATE TABLE jobs (
                id TEXT PRIMARY KEY, kind TEXT, status TEXT, stage TEXT, progress REAL,
                error TEXT, error_code TEXT, retryable INTEGER, request_json TEXT,
                result_json TEXT, created_at TEXT, updated_at TEXT, completed_at TEXT
            )
        """)
        db.execute("""
            INSERT INTO jobs VALUES (
                'legacy', 'summary', 'queued', 'queued', 0, NULL, NULL, 0, ?,
                NULL, '2026-01-01', '2026-01-01', NULL
            )
        """, (json.dumps({**SUMMARY, "destinations": {TEXT: "other"}}),))
        db.commit()
    finally:
        db.close()

    with start() as client:
        assert wait_terminal(client, "legacy")["status"] == "succeeded"
        forged = client.post(
            "/v1/jobs", headers=AUTH, json={**SUMMARY, "destinations": {TEXT: "other"}}
        )
        assert forged.status_code == 422
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 1

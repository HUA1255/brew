"""Bearer auth applies to every route, before body validation."""

from __future__ import annotations

from dataclasses import replace

import pytest

from helpers import AUTH, TOKEN, UNKNOWN_JOB_ID

ROUTES = [
    ("GET", "/v1/health"),
    ("GET", "/v1/capabilities"),
    ("POST", "/v1/resolve"),
    ("POST", "/v1/jobs"),
    ("GET", "/v1/jobs"),
    ("GET", f"/v1/jobs/{UNKNOWN_JOB_ID}"),
    ("GET", f"/v1/jobs/{UNKNOWN_JOB_ID}/result"),
    ("POST", f"/v1/jobs/{UNKNOWN_JOB_ID}/cancel"),
    ("POST", f"/v1/jobs/{UNKNOWN_JOB_ID}/retry"),
    ("DELETE", f"/v1/jobs/{UNKNOWN_JOB_ID}"),
    ("PUT", "/v1/xiaohongshu/cookies"),
    ("GET", f"/v1/jobs/{UNKNOWN_JOB_ID}/files"),
    ("GET", f"/v1/jobs/{UNKNOWN_JOB_ID}/files/{UNKNOWN_JOB_ID}/content"),
    ("DELETE", f"/v1/jobs/{UNKNOWN_JOB_ID}/files/{UNKNOWN_JOB_ID}"),
]

VALID_BODY = {
    "kind": "summary",
    "materials": [{"kind": "transcript", "content": "说话人 1：测试。"}],
}


def _send(client, method: str, path: str, headers=None, json=None):
    return client.request(method, path, headers=headers, json=json)


@pytest.mark.parametrize("method,path", ROUTES)
def test_route_without_token_returns_401(start, method, path):
    with start() as client:
        response = _send(client, method, path, json=VALID_BODY if method == "POST" else None)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {
        "detail": "Authorization: Bearer <TOKEN> is required",
        "error_code": "AUTH_REQUIRED",
        "stage": "auth",
    }


@pytest.mark.parametrize("method,path", ROUTES)
def test_route_with_wrong_token_returns_401(start, method, path):
    with start() as client:
        response = _send(
            client,
            method,
            path,
            headers={"Authorization": "Bearer nope"},
            json=VALID_BODY if method == "POST" else None,
        )

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_INVALID_TOKEN"
    assert response.json()["stage"] == "auth"
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("method,path", ROUTES)
def test_route_with_valid_token_is_not_rejected_by_auth(start, method, path):
    with start() as client:
        response = _send(
            client,
            method,
            path,
            headers=AUTH,
            json=VALID_BODY if method == "POST" else None,
        )

    assert response.status_code != 401


@pytest.mark.parametrize("key", ["token", "api_token"])
def test_query_token_is_rejected_even_with_valid_bearer(start, key):
    with start() as client:
        response = client.get(f"/v1/health?{key}={TOKEN}", headers=AUTH)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Query-string tokens are not accepted; send Authorization: Bearer instead",
        "error_code": "AUTH_QUERY_TOKEN_REJECTED",
        "stage": "auth",
    }
    assert response.headers["www-authenticate"] == "Bearer"


def test_auth_runs_before_body_validation(start):
    with start() as client:
        response = client.post(
            "/v1/jobs",
            content=b"{not even json",
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_REQUIRED"


def test_non_bearer_authorization_is_invalid(start):
    with start() as client:
        response = client.get(
            "/v1/health", headers={"Authorization": "Basic dXNlcjpwYXNz"}
        )

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_INVALID_TOKEN"


def test_empty_bearer_token_is_invalid(start):
    with start() as client:
        response = client.get("/v1/health", headers={"Authorization": "Bearer "})

    assert response.status_code == 401
    assert response.json()["error_code"] == "AUTH_INVALID_TOKEN"


BUSINESS = {"Authorization": "Bearer example-business"}


def test_business_token_can_submit_but_cannot_change_cookie(start, settings):
    with start(app_settings=replace(settings, business_token="example-business")) as client:
        assert client.post("/v1/jobs", json=VALID_BODY, headers=BUSINESS).status_code == 201
        response = client.put(
            "/v1/xiaohongshu/cookies",
            content=b"{",
            headers={**BUSINESS, "Content-Type": "application/json", "X-Role": "admin"},
        )
        assert response.status_code == 403
        assert response.json() == {
            "detail": "Administrative access required",
            "error_code": "AUTH_FORBIDDEN",
            "stage": "auth",
        }


@pytest.mark.parametrize("method,path", ROUTES)
def test_business_access_by_route(start, settings, method, path):
    headers = {**BUSINESS, "X-Forwarded-For": "127.0.0.1", "X-Role": "admin"}
    with start(app_settings=replace(settings, business_token="example-business")) as client:
        response = client.request(method, path, headers=headers)
        if method in {"PUT", "DELETE"} or path.endswith("/cancel"):
            assert response.status_code == 403
            assert response.json()["error_code"] == "AUTH_FORBIDDEN"
        else:
            assert response.status_code in {200, 404, 422}


@pytest.mark.parametrize(
    "values",
    [
        [AUTH["Authorization"], BUSINESS["Authorization"]],
        [BUSINESS["Authorization"], AUTH["Authorization"]],
        [AUTH["Authorization"], AUTH["Authorization"]],
        [b"Bearer \xff"],
        ["Bearer "],
        ["Bearer  example-business"],
    ],
)
def test_ambiguous_or_malformed_admin_credentials(start, settings, values):
    headers = [("Authorization", value) for value in values]
    with start(app_settings=replace(settings, business_token="example-business")) as client:
        response = client.delete(f"/v1/jobs/{UNKNOWN_JOB_ID}", headers=headers)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.json()["error_code"] == "AUTH_INVALID_TOKEN"


@pytest.mark.parametrize("key", ["business_token", "access_token", "admin_token"])
def test_sensitive_route_rejects_url_credentials(start, key):
    with start() as client:
        response = client.delete(f"/v1/jobs/{UNKNOWN_JOB_ID}?{key}=example", headers=AUTH)
        assert response.status_code == 401
        assert response.json()["error_code"] == "AUTH_QUERY_TOKEN_REJECTED"


def test_forwarding_headers_cannot_replace_authentication(start):
    with start() as client:
        response = client.put(
            "/v1/xiaohongshu/cookies",
            headers={"X-Forwarded-For": "127.0.0.1", "X-Role": "admin"},
            json={"cookie": "example=synthetic"},
        )
        assert response.status_code == 401
        assert response.json()["error_code"] == "AUTH_REQUIRED"

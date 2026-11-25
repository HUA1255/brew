"""Bearer auth applies to every route, before body validation."""

from __future__ import annotations

import pytest

from helpers import AUTH, TOKEN, UNKNOWN_JOB_ID

ROUTES = [
    ("GET", "/v1/health"),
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

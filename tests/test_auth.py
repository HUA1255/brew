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


@pytest.mark.parametrize("mode,ip", [
    ("token", "192.0.2.2"),
    ("local", "127.0.0.1"),
    ("trusted_network", "2001:db8::1"),
])
@pytest.mark.parametrize("method,path", ROUTES)
def test_business_access_by_route(start, settings, mode, ip, method, path):
    policy = replace(
        settings, access_mode=mode, trusted_ip="2001:db8:0::1",
        business_token="example-business",
    )
    headers = {"X-Forwarded-For": "127.0.0.1", "X-Role": "admin"}
    if mode == "token":
        headers.update(BUSINESS)
    with start(app_settings=policy, client_address=(ip, 50000)) as client:
        response = client.request(method, path, headers=headers)
        if method in {"PUT", "DELETE"} or path.endswith("/cancel"):
            assert response.status_code == 403
            assert response.json()["error_code"] == "AUTH_FORBIDDEN"
        else:
            assert response.status_code in {200, 404, 422}


@pytest.mark.parametrize("mode", ["trusted_network", "local"])
@pytest.mark.parametrize("address", [None, ("bad", 42), ("192.0.2.4", 42)])
def test_wrong_peer_cannot_use_forwarding_or_business_token(start, settings, mode, address):
    policy = replace(settings, access_mode=mode, trusted_ip="192.0.2.3",
                     business_token="example-business")
    spoof = {"X-Forwarded-For": "192.0.2.3", "Forwarded": "for=127.0.0.1"}
    with start(app_settings=policy, client_address=address) as client:
        assert client.get("/v1/health", headers=spoof).status_code == 401
        assert client.get("/v1/health", headers=spoof | BUSINESS).status_code == 403


def test_trusted_source_does_not_override_bad_credentials(start, settings):
    ip = "192.0.2.3"
    policy = replace(settings, access_mode="trusted_network", trusted_ip=ip)
    with start(app_settings=policy, client_address=(ip, 50000)) as client:
        assert client.post("/v1/jobs", json=VALID_BODY).status_code == 201
        bad = {"Authorization": "Bearer wrong"}
        assert client.get("/v1/health", headers=bad).status_code == 401
        assert client.get("/v1/health?token=bad").status_code == 401
        assert client.delete(f"/v1/jobs/{UNKNOWN_JOB_ID}", headers=AUTH).status_code == 404


@pytest.mark.parametrize("mode, ip, headers", [
    ("token", "192.0.2.2", BUSINESS),
    ("local", "127.0.0.1", {}),
    ("local", "127.0.0.1", BUSINESS),
    ("trusted_network", "192.0.2.3", {}),
    ("trusted_network", "192.0.2.3", BUSINESS),
])
def test_manifest_reports_active_mode(start, settings, mode, ip, headers):
    policy = replace(settings, access_mode=mode, trusted_ip="192.0.2.3",
                     business_token="example-business")
    with start(app_settings=policy, client_address=(ip, 50000)) as client:
        response = client.get("/v1/capabilities", headers=headers)
    assert response.status_code == 200
    assert response.headers.get_list("X-Node-Access-Mode") == [mode]


@pytest.mark.parametrize("mode, headers, status", [
    ("token", {}, 401),
    ("local", BUSINESS, 403),
    ("trusted_network", {}, 401),
    ("trusted_network", BUSINESS, 403),
])
def test_rejected_manifest_omits_mode(start, settings, mode, headers, status):
    policy = replace(settings, access_mode=mode, trusted_ip="192.0.2.3",
                     business_token="example-business")
    with start(app_settings=policy, client_address=("192.0.2.4", 50000)) as client:
        response = client.get("/v1/capabilities", headers=headers)
    assert response.status_code == status
    assert "X-Node-Access-Mode" not in response.headers

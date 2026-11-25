"""Routing errors, 500 handling and disabled docs routes."""

from __future__ import annotations

from helpers import AUTH


def test_unknown_route_is_404_not_found(start):
    with start() as client:
        response = client.get("/v1/does-not-exist", headers=AUTH)

    assert response.status_code == 404
    assert response.json() == {
        "detail": "接口不存在",
        "error_code": "NOT_FOUND",
        "stage": "routing",
    }


def test_wrong_method_is_405(start):
    with start() as client:
        response = client.put("/v1/health", headers=AUTH)

    assert response.status_code == 405
    assert response.json() == {
        "detail": "请求方法不被允许",
        "error_code": "METHOD_NOT_ALLOWED",
        "stage": "routing",
    }


def test_unexpected_error_is_generic_500(start, monkeypatch):
    def boom(**kwargs):
        raise RuntimeError("super secret internal failure")

    with start(raise_server_exceptions=False) as client:
        monkeypatch.setattr(client.app.state.store, "list", boom)
        response = client.get("/v1/jobs", headers=AUTH)

    assert response.status_code == 500
    assert response.json() == {
        "detail": "服务器内部错误",
        "error_code": "INTERNAL_ERROR",
        "stage": "server",
    }
    assert "super secret" not in response.text


def test_docs_and_openapi_routes_are_disabled(start):
    with start() as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            response = client.get(path, headers=AUTH)
            assert response.status_code == 404
            assert response.json()["error_code"] == "NOT_FOUND"

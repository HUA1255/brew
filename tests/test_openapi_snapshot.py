"""The committed OpenAPI snapshot is the contract."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "openapi.json"
REGENERATE = "run `uv run python scripts/export_openapi.py` and commit openapi.json"


def _snapshot_bytes() -> bytes:
    assert SNAPSHOT.exists(), f"openapi.json is missing; {REGENERATE}"
    return SNAPSHOT.read_bytes()


def test_snapshot_is_utf8_lf_with_one_trailing_newline():
    raw = _snapshot_bytes()
    assert raw.endswith(b"\n")
    assert not raw.endswith(b"\n\n")
    assert b"\r\n" not in raw
    raw.decode("utf-8")


def test_openapi_matches_the_snapshot():
    from brew.app import create_app
    from brew.config import Settings

    expected = json.loads(_snapshot_bytes().decode("utf-8"))
    actual = create_app(Settings.for_openapi()).openapi()
    assert actual == expected, f"OpenAPI changed; {REGENERATE}"


def test_summary_type_enum_includes_tuwen():
    schema = json.loads(_snapshot_bytes().decode("utf-8"))
    prop = schema["components"]["schemas"]["SummaryJobRequest"]["properties"]["type"]
    enums = [branch["enum"] for branch in prop["anyOf"] if "enum" in branch]
    assert enums == [["会议", "口述灵感", "课程讲座", "视频", "图文"]]


def test_every_documented_path_is_under_v1():
    schema = json.loads(_snapshot_bytes().decode("utf-8"))
    paths = schema["paths"]
    assert paths
    for path in paths:
        assert path.startswith("/v1/"), path


def test_documented_routes():
    schema = json.loads(_snapshot_bytes().decode("utf-8"))
    observations = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
    }
    assert observations == {
        ("GET", "/v1/health"),
        ("POST", "/v1/jobs"),
        ("GET", "/v1/jobs"),
        ("GET", "/v1/jobs/{job_id}"),
        ("GET", "/v1/jobs/{job_id}/result"),
        ("POST", "/v1/jobs/{job_id}/cancel"),
        ("POST", "/v1/jobs/{job_id}/retry"),
        ("DELETE", "/v1/jobs/{job_id}"),
        ("GET", "/v1/jobs/{job_id}/files"),
        ("GET", "/v1/jobs/{job_id}/files/{file_id}/content"),
        ("DELETE", "/v1/jobs/{job_id}/files/{file_id}"),
        ("POST", "/v1/resolve"),
        ("PUT", "/v1/xiaohongshu/cookies"),
    }


def test_cookie_route_is_write_only():
    schema = json.loads(_snapshot_bytes().decode("utf-8"))
    operations = schema["paths"]["/v1/xiaohongshu/cookies"]
    assert set(operations) == {"put"}

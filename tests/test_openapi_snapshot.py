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


def _schema() -> dict:
    return json.loads(_snapshot_bytes().decode("utf-8"))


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
    schema = _schema()
    prop = schema["components"]["schemas"]["SummaryJobRequest"]["properties"]["type"]
    enums = [branch["enum"] for branch in prop["anyOf"] if "enum" in branch]
    assert enums == [["会议", "口述灵感", "课程讲座", "视频", "图文"]]


def test_read_images_request_is_documented():
    schema = _schema()
    request_body = schema["paths"]["/v1/jobs"]["post"]["requestBody"]["content"][
        "application/json"
    ]["schema"]
    assert request_body["discriminator"]["mapping"]["read_images"] == (
        "#/components/schemas/ReadImagesJobRequest"
    )
    request = schema["components"]["schemas"]["ReadImagesJobRequest"]
    assert set(request["properties"]) == {"kind", "source_job_id", "file_ids"}
    assert request["required"] == ["kind", "source_job_id"]
    assert request["properties"]["file_ids"]["anyOf"][0]["type"] == "array"
    assert request["additionalProperties"] is False


def test_every_operation_documents_bearer_auth():
    schema = _schema()
    schemes = schema["components"]["securitySchemes"]
    assert schemes["HTTPBearer"] == {"type": "http", "scheme": "bearer"}
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            assert operation["security"] == [{"HTTPBearer": []}], (method, path)


def test_every_documented_path_is_under_v1():
    schema = _schema()
    paths = schema["paths"]
    assert paths
    for path in paths:
        assert path.startswith("/v1/"), path


def test_documented_routes():
    schema = _schema()
    observations = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
    }
    assert observations == {
        ("GET", "/v1/health"),
        ("GET", "/v1/capabilities"),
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
    schema = _schema()
    operations = schema["paths"]["/v1/xiaohongshu/cookies"]
    assert set(operations) == {"put"}


def _component(schema: dict, ref: str) -> dict:
    prefix = "#/components/schemas/"
    assert ref.startswith(prefix), ref
    return schema["components"]["schemas"][ref.removeprefix(prefix)]


def _result_response_schema(schema: dict) -> dict:
    response = schema["paths"]["/v1/jobs/{job_id}/result"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    return _component(schema, response["$ref"])


def test_job_result_is_discriminated_by_kind():
    schema = _schema()
    response = _result_response_schema(schema)
    assert response["discriminator"] == {
        "propertyName": "kind",
        "mapping": {
            "summary": "#/components/schemas/SummaryJobResult",
            "collect": "#/components/schemas/CollectJobResult",
            "read_images": "#/components/schemas/ReadImagesJobResult",
            "essay": "#/components/schemas/EssayJobResult",
        },
    }
    assert [branch["$ref"] for branch in response["oneOf"]] == [
        "#/components/schemas/SummaryJobResult",
        "#/components/schemas/CollectJobResult",
        "#/components/schemas/ReadImagesJobResult",
        "#/components/schemas/EssayJobResult",
    ]


def test_summary_result_schema():
    schema = _schema()
    wrapper = _component(schema, "#/components/schemas/SummaryJobResult")
    assert wrapper["properties"]["kind"]["const"] == "summary"
    result = _component(schema, wrapper["properties"]["result"]["$ref"])
    assert set(result["properties"]) == {"type", "markdown"}
    assert result["required"] == ["type", "markdown"]
    assert result["properties"]["type"]["enum"] == [
        "会议",
        "口述灵感",
        "课程讲座",
        "视频",
        "图文",
    ]
    assert result["properties"]["markdown"]["type"] == "string"


def test_collect_result_schema():
    schema = _schema()
    wrapper = _component(schema, "#/components/schemas/CollectJobResult")
    assert wrapper["properties"]["kind"]["const"] == "collect"
    variants = wrapper["properties"]["result"]["anyOf"]
    result = _component(schema, variants[0]["$ref"])
    wechat = _component(schema, variants[1]["$ref"])
    assert wechat["properties"]["platform"]["const"] == "wechat"
    assert {"account", "images", "text", "files"} <= set(wechat["required"])
    post = _component(schema, variants[2]["$ref"])
    assert post["properties"]["platform"]["const"] == "x"
    assert {"images", "text", "files", "video_url", "quote"} <= set(post["required"])
    fields = {
        "note_id",
        "canonical_url",
        "kind",
        "title",
        "desc",
        "author",
        "author_id",
        "published_at",
        "tags",
        "counts",
        "video_url",
        "files",
    }
    assert set(result["properties"]) == fields
    assert set(result["required"]) == fields
    assert result["properties"]["kind"]["enum"] == ["image", "video", "mixed"]
    assert result["properties"]["published_at"]["anyOf"][1] == {"type": "null"}
    assert result["properties"]["video_url"]["anyOf"][1] == {"type": "null"}
    assert result["properties"]["files"]["items"]["$ref"] == (
        "#/components/schemas/FileMetadata"
    )
    assert result["properties"]["counts"]["$ref"] == (
        "#/components/schemas/NoteCounts"
    )
    counts = _component(schema, "#/components/schemas/NoteCounts")
    assert set(counts["properties"]) == {"liked", "collected", "commented", "shared"}


def test_read_images_result_schema():
    schema = _schema()
    wrapper = _component(schema, "#/components/schemas/ReadImagesJobResult")
    assert wrapper["properties"]["kind"]["const"] == "read_images"
    result = _component(schema, wrapper["properties"]["result"]["$ref"])
    assert set(result["properties"]) == {"source_job_id", "images", "material"}
    assert set(result["required"]) == {"source_job_id", "images", "material"}
    assert result["properties"]["material"]["type"] == "string"
    image = _component(schema, result["properties"]["images"]["items"]["$ref"])
    assert set(image["properties"]) == {
        "file_id",
        "filename",
        "text",
        "description",
        "error_code",
        "error",
    }
    assert set(image["required"]) == {"file_id", "filename", "text", "description"}
    for field in ("file_id", "filename", "text", "description"):
        assert image["properties"][field]["type"] == "string"
    for field in ("error_code", "error"):
        assert image["properties"][field]["anyOf"] == [
            {"type": "string"},
            {"type": "null"},
        ]


def test_job_submission_and_retry_document_missing_dependencies():
    schema = _schema()
    for path in ("/v1/jobs", "/v1/jobs/{job_id}/retry"):
        error = schema["paths"][path]["post"]["responses"]["503"]
        body = error["content"]["application/json"]["schema"]
        assert set(_component(schema, body["$ref"])["required"]) == {
            "detail", "error_code", "stage"
        }


def test_sensitive_operations_document_forbidden():
    paths = _schema()["paths"]
    for path, verb in [
        ("/v1/jobs/{job_id}/cancel", "post"),
        ("/v1/jobs/{job_id}", "delete"),
        ("/v1/jobs/{job_id}/files/{file_id}", "delete"),
        ("/v1/xiaohongshu/cookies", "put"),
    ]:
        response = paths[path][verb]["responses"]["403"]
        assert "AUTH_FORBIDDEN" in response["description"]
        assert response["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }


def test_manifest_documents_required_access_mode_on_success():
    responses = _schema()["paths"]["/v1/capabilities"]["get"]["responses"]
    header = responses["200"]["headers"]["X-Node-Access-Mode"]
    assert header["required"] is True
    assert header["schema"] == {
        "type": "string", "enum": ["token", "local", "trusted_network"]
    }


def test_model_conditions_and_precondition_failure():
    paths = _schema()["paths"]
    names = {"X-Brew-Summary-Model", "X-Brew-Vision-Model", "X-Brew-Search-Provider"}
    advertised = paths["/v1/capabilities"]["get"]["responses"]["200"]["headers"]
    assert names <= advertised.keys()
    for path in ("/v1/jobs", "/v1/jobs/{job_id}/retry"):
        operation = paths[path]["post"]
        assert "412" in operation["responses"]
        headers = {
            p["name"] for p in operation["parameters"]
            if p["in"] == "header" and not p.get("required")
        }
        assert names <= headers

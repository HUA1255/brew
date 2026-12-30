"""Offline examples for the capability manifest."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

import brew
from brew.api.files import FileListResponse
from brew.api.jobs import ReadImagesJobRequest, ReadImagesJobResult
from helpers import AUTH

SAMPLES = Path(__file__).parent / "samples" / "capabilities"


def sample(name):
    return json.loads((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))


def test_content_manifest():
    manifest = sample("manifest")
    validate(manifest)
    assert manifest["product"] == "brew"
    assert manifest["product_version"] == "1.0.0"
    assert manifest["instance_id"] == "content-b"
    assert manifest["revision"] == 12
    capabilities = manifest["capabilities"]
    assert len(capabilities) == 5
    assert {item["id"] for item in capabilities if item["ready"]} == {
        "link.resolve", "content.collect", "text.summarize",
    }
    assert {item["id"] for item in capabilities if not item["ready"]} == {
        "image.read", "research.essay",
    }


@pytest.mark.parametrize(
    "field, value",
    [("document", "offer.catalog"), ("protocol", 2), ("major", 2),
     ("major", True), ("ready", "false"), ("binding", "brew.delete.v1")],
)
def test_reject_incompatible_manifest(field, value):
    manifest = sample("manifest")
    target = manifest if field in manifest else manifest["capabilities"][0]
    target[field] = value
    with pytest.raises(ValueError, match=field):
        validate(manifest)


def validate(manifest):
    if manifest["document"] != "node.manifest":
        raise ValueError("document")
    if type(manifest["protocol"]) is not int or manifest["protocol"] != 1:
        raise ValueError("protocol")
    for item in manifest["capabilities"]:
        if type(item["major"]) is not int or item["major"] != 1:
            raise ValueError("major")
        if type(item["ready"]) is not bool:
            raise ValueError("ready")
        if item["id"] not in BINDINGS or item["binding"] != BINDINGS[item["id"]]:
            raise ValueError("binding")


BINDINGS = {
    "link.resolve": "brew.resolve.v1",
    "content.collect": "brew.collect.v1",
    "image.read": "brew.read_images.v1",
    "text.summarize": "brew.summary.v1",
    "research.essay": "brew.essay.v1",
}


@pytest.mark.parametrize(
    "name, search_ready, model_ready",
    [("manifest", False, True), ("no_models", True, False)],
)
def test_essay_requires_both_search_and_text_model(name, search_ready, model_ready):
    items = {item["id"]: item for item in sample(name)["capabilities"]}
    essay = items["research.essay"]
    assert essay["search"]["accepts"] == ["search.query"]
    assert essay["search"]["produces"] == ["link.url"]
    assert essay["search"]["ready"] is search_ready
    assert items["text.summarize"]["ready"] is model_ready
    assert essay["ready"] is False


def test_no_models_leaves_only_resolve_and_collect_ready():
    baseline = sample("manifest")
    manifest = sample("no_models")
    validate(manifest)
    for item in baseline["capabilities"]:
        if item["id"] == "text.summarize":
            item["ready"] = False
        if item["id"] == "research.essay":
            item["search"]["ready"] = True
    assert manifest == baseline
    assert {item["id"] for item in manifest["capabilities"] if item["ready"]} == {
        "link.resolve", "content.collect",
    }


def test_read_only_from_same_instance_even_if_job_ids_match():
    manifest = sample("manifest")
    by_id = {item["id"]: item for item in manifest["capabilities"]}
    assert by_id["image.read"]["requires"] == [
        {"capability": "content.collect", "placement": "same_instance"}
    ]
    assert "collection.ref" in by_id["content.collect"]["produces"]
    assert by_id["image.read"]["accepts"] == ["collection.ref"]
    ref = {"instance_id": "content-b", "source_job_id": "album"}
    with pytest.raises(ValueError, match="not ready"):
        read_request(manifest, ref)
    by_id["image.read"]["ready"] = True
    request = ReadImagesJobRequest.model_validate(read_request(manifest, ref))
    assert request.source_job_id == "album"
    with pytest.raises(ValueError, match="same_instance"):
        read_request(manifest, {**ref, "instance_id": "content-a"})


def read_request(manifest, ref):
    validate(manifest)
    read = next(c for c in manifest["capabilities"] if c["id"] == "image.read")
    if not read["ready"]:
        raise ValueError("image.read not ready")
    if ref["instance_id"] != manifest["instance_id"]:
        raise ValueError("same_instance")
    return {"kind": "read_images", "source_job_id": ref["source_job_id"]}


def test_partial_read_keeps_the_failure_outside_ocr_material():
    response = ReadImagesJobResult.model_validate(sample("partial_read"))
    assert response.result.source_job_id == "album"
    good, failed = response.result.images
    assert good.text == "示例" and good.description == "方框"
    assert good.file_id == "first" and good.error_code is None
    assert failed.file_id == "second" and failed.error_code == "INVALID_IMAGE"
    assert failed.error and not failed.text and not failed.description
    assert response.result.material == "## 图 1\n文字：示例\n内容：方框"


def test_missing_attachment_despite_consistent_file_listing():
    case = sample("incomplete_attachments")
    files = FileListResponse.model_validate(case["listing"])
    assert len(files.items) == files.total == 1
    present = {item.id for item in files.items}
    assert set(case["required_file_ids"]) - present == {"second"}
    assert present == {"first"}


@pytest.mark.parametrize(
    "capability, inputs, outputs, destinations",
    [
        (
            "link.resolve",
            {"link.url"},
            {"link.metadata", "media.direct"},
            {"external_site"},
        ),
        (
            "content.collect",
            {"link.url"},
            {"article.md", "collection.ref"},
            {"external_site"},
        ),
        (
            "image.read",
            {"collection.ref"},
            {"ocr.txt", "image.report"},
            {"external_vision_model"},
        ),
        (
            "text.summarize",
            {"transcript.md", "article.md", "ocr.txt"},
            {"summary.md"},
            {"external_text_model"},
        ),
        (
            "research.essay",
            {"essay.prompt", "essay.avoid_titles"},
            {"essay.md", "references.json"},
            {"external_search", "external_site", "external_text_model"},
        ),
    ],
)
def test_materials_and_data_use(capability, inputs, outputs, destinations):
    items = sample("manifest")["capabilities"]
    item = next(item for item in items if item["id"] == capability)
    assert item["execution"] == ("sync" if capability == "link.resolve" else "job")
    assert set(item["accepts"]) == inputs
    assert set(item["produces"]) == outputs
    assert set(item["data_use"]) == destinations


def test_manifest_matches_sample_with_only_text_model(start, settings):
    with start(app_settings=replace(settings, vision_model="")) as client:
        response = client.get("/v1/capabilities", headers=AUTH)
        assert response.status_code == 200
        manifest = response.json()
    expected = sample("manifest")
    expected["product_version"] = brew.__version__
    expected["instance_id"] = manifest["instance_id"]
    expected["revision"] = 1
    assert manifest == expected


@pytest.mark.parametrize(
    "overrides, summary, vision, search, essay",
    [
        ({"opencode_api_key": ""}, False, False, False, False),
        ({"opencode_api_key": "", "search_api_key": "example"}, False, False, True, False),
        ({"summary_model": ""}, False, True, False, False),
        ({"vision_model": ""}, True, False, False, False),
        ({"search_api_key": "example"}, True, True, True, True),
        ({"search_api_key": "example", "search_provider": "other"}, True, True, False, False),
    ],
)
def test_manifest_tracks_independent_dependencies(
    start, settings, overrides, summary, vision, search, essay, fake_model, fake_fetcher
):
    with start(app_settings=replace(settings, **overrides)) as client:
        manifest = client.get("/v1/capabilities", headers=AUTH).json()
    items = {item["id"]: item for item in manifest["capabilities"]}
    assert items["link.resolve"]["ready"] is True
    assert items["content.collect"]["ready"] is True
    assert items["image.read"]["ready"] is vision
    assert items["text.summarize"]["ready"] is summary
    assert items["research.essay"]["search"]["ready"] is search
    assert items["research.essay"]["ready"] is essay
    assert fake_model.requests == []
    assert fake_fetcher.calls == []


def test_manifest_identity_follows_job_database_across_restarts(start, settings):
    with start() as client:
        first = client.get("/v1/capabilities", headers=AUTH).json()
    with start(app_settings=replace(settings, opencode_api_key="")) as client:
        restarted = client.get("/v1/capabilities", headers=AUTH).json()
    other = replace(settings, db_path=settings.data_dir / "other.db")
    with start(app_settings=other) as client:
        separate = client.get("/v1/capabilities", headers=AUTH).json()

    assert first["instance_id"]
    assert restarted["instance_id"] == first["instance_id"]
    assert restarted["revision"] == first["revision"]
    assert first["instance_id"] != separate["instance_id"]
    ref = {"instance_id": first["instance_id"], "source_job_id": "album"}
    with pytest.raises(ValueError, match="same_instance"):
        read_request(separate, ref)

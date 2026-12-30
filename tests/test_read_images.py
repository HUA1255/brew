"""HTTP tests for ``kind="read_images"``: a vision model reads collected images."""

from __future__ import annotations

import base64
import io
import time
from dataclasses import replace
from pathlib import Path

import pillow_heif
import pytest
from PIL import Image

from helpers import AUTH, UNKNOWN_JOB_ID, material, submit, wait_for, wait_terminal

pillow_heif.register_heif_opener()

SAMPLES = Path(__file__).parent / "samples" / "xhs"

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
LIVE_ID = "68a1b2c3d4e5f60718293a4f"
VIDEO_ORIGIN_ID = "68a1b2c3d4e5f60718293a4c"

IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
LIVE_URL = (
    f"https://www.xiaohongshu.com/explore/{LIVE_ID}"
    "?xsec_token=TOKEN_LIVE&xsec_source=pc_share"
)
VIDEO_URL = (
    f"https://www.xiaohongshu.com/explore/{VIDEO_ORIGIN_ID}"
    "?xsec_token=TOKEN_ORIGIN&xsec_source=pc_share"
)

IMAGE_MEDIA = [
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/bbb222",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/ccc333",
]
LIVE_MEDIA = [
    "https://sns-img-bd.xhscdn.com/notes/2026/11/26/live001",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/26/live002",
]
LIVE_VIDEO = "https://sns-video-bd.xhscdn.com/live-002"

JPEG = b"\xff\xd8\xff\xe0fake-jpeg-payload"
PNG = b"\x89PNG\r\n\x1a\nfake-png-payload"
WEBP = b"RIFF\x00\x00\x00\x00WEBPfake-webp-payload"
AVIF = b"\x00\x00\x00 ftypaviffake-avif-payload"
MP4 = b"\x00\x00\x00\x18ftypmp42fake-mp4-payload"


def heic_payload() -> bytes:
    """A real HEIC image, like the one Xiaohongshu serves for some notes."""
    buffer = io.BytesIO()
    Image.new("RGB", (48, 72), (200, 40, 40)).save(buffer, format="HEIF")
    return buffer.getvalue()

READ_PROMPT = (
    "你是读图助手。请读出图片上的文字，并概述图片内容。\n"
    '只输出 JSON，格式为 {"text": "图上的文字，没有就空字符串", '
    '"description": "一句话描述图片内容"}，不要输出其他内容。'
)
READ_SYSTEM = "你只负责读图，回复必须是一个 JSON 对象。"

VISION_REPLIES = [
    '{"text": "第一张：周末散步", "description": "河边小路的照片"}',
    '{"text": "", "description": "一张城市夜景"}',
    '```json\n{"text": "第三张文字", "description": "书店一角"}\n```',
]


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def submit_collect(client, url: str):
    return client.post("/v1/jobs", headers=AUTH, json={"kind": "collect", "url": url})


def collect_images(
    client,
    fake_fetcher,
    *,
    url: str = IMAGE_URL,
    page: str = "image_note.html",
    media: list[str] | None = None,
    payloads: list[bytes] | None = None,
    content_types: list[str | None] | None = None,
) -> tuple[dict, list[dict]]:
    """Run a real collect job, returning the job and its stored files."""
    media = media or IMAGE_MEDIA
    payloads = payloads or [JPEG, PNG, WEBP]
    content_types = content_types or ["image/jpeg", "image/png", "image/webp"]
    fake_fetcher.add_page(url, sample(page), final_url=url)
    for media_url, payload, content_type in zip(media, payloads, content_types):
        fake_fetcher.add_bytes(media_url, payload, content_type=content_type)

    created = submit_collect(client, url)
    assert created.status_code == 201, created.text
    job = wait_terminal(client, created.json()["id"])
    assert job["status"] == "succeeded", job
    files = client.get(f"/v1/jobs/{job['id']}/files", headers=AUTH).json()["items"]
    return job, files


def submit_read(client, source_job_id: str, *, file_ids=None, headers=None):
    payload: dict = {"kind": "read_images", "source_job_id": source_job_id}
    if file_ids is not None:
        payload["file_ids"] = file_ids
    return client.post(
        "/v1/jobs", headers=headers if headers is not None else AUTH, json=payload
    )


def test_read_images_reads_text_in_stored_image_order(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        assert [item["filename"] for item in files] == ["01.jpg", "02.png", "03.webp"]

        fake_model.vision_replies = list(VISION_REPLIES)
        created = submit_read(client, collect["id"])
        assert created.status_code == 201, created.text
        job = wait_terminal(client, created.json()["id"])

        assert job["status"] == "succeeded"
        assert job["stage"] == "done"
        assert job["progress"] == 1.0
        assert job["error"] is None
        assert job["error_code"] is None

        body = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()

    assert body["job_id"] == job["id"]
    assert body["status"] == "succeeded"
    assert body["kind"] == "read_images"
    result = body["result"]
    assert result["source_job_id"] == collect["id"]
    assert result["images"] == [
        {
            "file_id": files[0]["id"],
            "filename": "01.jpg",
            "text": "第一张：周末散步",
            "description": "河边小路的照片",
            "error_code": None,
            "error": None,
        },
        {
            "file_id": files[1]["id"],
            "filename": "02.png",
            "text": "",
            "description": "一张城市夜景",
            "error_code": None,
            "error": None,
        },
        {
            "file_id": files[2]["id"],
            "filename": "03.webp",
            "text": "第三张文字",
            "description": "书店一角",
            "error_code": None,
            "error": None,
        },
    ]
    assert result["material"] == (
        "## 图 1\n文字：第一张：周末散步\n内容：河边小路的照片\n\n"
        "## 图 2\n文字：\n内容：一张城市夜景\n\n"
        "## 图 3\n文字：第三张文字\n内容：书店一角"
    )

    requests = fake_model.vision_requests
    assert len(requests) == 3
    expected = [
        ("data:image/jpeg;base64,", JPEG),
        ("data:image/png;base64,", PNG),
        ("data:image/webp;base64,", WEBP),
    ]
    for request, (prefix, payload) in zip(requests, expected):
        body_json = request["json"]
        assert body_json["model"] == "qwen-vl-max"
        assert body_json["temperature"] == 0.0
        messages = body_json["messages"]
        assert messages[0] == {"role": "system", "content": READ_SYSTEM}
        content = messages[1]["content"]
        assert content[0] == {"type": "text", "text": READ_PROMPT}
        assert content[1]["type"] == "image_url"
        assert content[1]["image_url"]["url"] == (
            prefix + base64.b64encode(payload).decode("ascii")
        )


def test_read_images_uses_the_configured_vision_model(
    start, fake_fetcher, fake_model, settings
):
    with start(
        app_settings=replace(settings, vision_model="qwen-vl-plus")
    ) as client:
        collect, _ = collect_images(client, fake_fetcher)
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "succeeded"
    assert fake_model.vision_requests[0]["json"]["model"] == "qwen-vl-plus"


def test_empty_file_ids_means_all_images(start, fake_fetcher, fake_model):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        fake_model.vision_replies = list(VISION_REPLIES)
        created = submit_read(client, collect["id"], file_ids=[])
        assert created.status_code == 201, created.text
        job = wait_terminal(client, created.json()["id"])
        result = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()[
            "result"
        ]

    assert job["status"] == "succeeded"
    assert [image["file_id"] for image in result["images"]] == [
        item["id"] for item in files
    ]


def test_explicit_file_ids_follow_request_order_and_dedupe(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        fake_model.vision_replies = [
            '{"text": "三", "description": "webp"}',
            '{"text": "一", "description": "jpeg"}',
            '{"text": "二", "description": "png"}',
        ]
        created = submit_read(
            client,
            collect["id"],
            file_ids=[files[2]["id"], files[0]["id"], files[2]["id"], files[1]["id"]],
        )
        assert created.status_code == 201, created.text
        job = wait_terminal(client, created.json()["id"])
        result = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()[
            "result"
        ]

    assert [image["file_id"] for image in result["images"]] == [
        files[2]["id"],
        files[0]["id"],
        files[1]["id"],
    ]
    assert [image["filename"] for image in result["images"]] == [
        "03.webp",
        "01.jpg",
        "02.png",
    ]
    assert [image["text"] for image in result["images"]] == ["三", "一", "二"]

    assert len(fake_model.vision_requests) == 3
    urls = [
        request["json"]["messages"][1]["content"][1]["image_url"]["url"]
        for request in fake_model.vision_requests
    ]
    assert urls[0].startswith("data:image/webp;base64,")
    assert urls[1].startswith("data:image/jpeg;base64,")
    assert urls[2].startswith("data:image/png;base64,")


def test_read_images_reports_read_stage_and_initial_progress(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.gate.clear()
        job_id = submit_read(client, collect["id"]).json()["id"]

        job = wait_for(client, job_id, lambda item: item["status"] == "running")
        assert job["stage"] == "read"
        assert job["progress"] == 0.2

        fake_model.gate.set()
        done = wait_terminal(client, job_id)

    assert done["status"] == "succeeded"
    assert done["stage"] == "done"


def test_material_can_be_submitted_as_summary_ocr_material(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.vision_replies = list(VISION_REPLIES)
        read_job = wait_terminal(
            client, submit_read(client, collect["id"]).json()["id"]
        )
        assert read_job["status"] == "succeeded"
        read_body = client.get(
            f"/v1/jobs/{read_job['id']}/result", headers=AUTH
        ).json()
        read_material = read_body["result"]["material"]

        summary = submit(
            client,
            [material("ocr", read_material)],
            job_type="图文",
        )
        assert summary.status_code == 201, summary.text
        summary_job = wait_terminal(client, summary.json()["id"])

    assert summary_job["status"] == "succeeded"
    prompt = fake_model.summary_prompts[-1]
    assert prompt.endswith("图上文字：\n" + read_material)
    assert "第一张：周末散步" in prompt
    assert "书店一角" in prompt


@pytest.mark.parametrize(
    ("mode", "error_code"),
    [
        ("401", "MODEL_UNAUTHORIZED"),
        ("403", "MODEL_UNAUTHORIZED"),
        ("500", "MODEL_UPSTREAM_ERROR"),
        ("transport", "MODEL_UNREACHABLE"),
        ("non_json", "MODEL_BAD_RESPONSE"),
        ("bad_shape", "MODEL_BAD_RESPONSE"),
        ("blank", "MODEL_BAD_RESPONSE"),
    ],
)
def test_vision_model_failure_is_retryable(
    start, fake_fetcher, fake_model, mode, error_code
):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.vision_mode = mode
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH)

    assert job["status"] == "failed"
    assert job["stage"] == "failed"
    assert job["error_code"] == error_code
    assert job["retryable"] is True
    assert result.status_code == 409
    assert result.json()["error_code"] == "JOB_NOT_SUCCEEDED"
    # Every image is attempted; only "all of them failed" fails the job.
    assert len(fake_model.vision_requests) == 3


@pytest.mark.parametrize(
    "reply",
    [
        "not json at all",
        '{"text": "只有文字"}',
        '{"description": "只有描述"}',
        '{"text": 1, "description": "类型不对"}',
        "[]",
    ],
)
def test_malformed_vision_json_is_bad_response(
    start, fake_fetcher, fake_model, reply
):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.vision_reply = reply
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["status"] == "failed"
    assert job["error_code"] == "MODEL_BAD_RESPONSE"
    assert job["retryable"] is True


def test_vision_failure_detail_names_the_read_image_purpose(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.vision_mode = "500"
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)

    assert job["error_code"] == "MODEL_UPSTREAM_ERROR"
    assert "读图失败" in job["error"]
    assert "摘要失败" not in job["error"]


def test_one_failed_image_does_not_fail_the_job(start, fake_fetcher, fake_model):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        fake_model.vision_modes = ["400", "ok", "ok"]
        fake_model.vision_replies = [VISION_REPLIES[1], VISION_REPLIES[2]]
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)
        body = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    assert job["error"] is None
    images = body["result"]["images"]
    assert images[0]["file_id"] == files[0]["id"]
    assert images[0]["text"] == ""
    assert images[0]["description"] == ""
    assert images[0]["error_code"] == "MODEL_UPSTREAM_ERROR"
    assert "fake upstream error" in images[0]["error"]
    assert [image["text"] for image in images[1:]] == ["", "第三张文字"]
    assert [image["error_code"] for image in images[1:]] == [None, None]
    # Only the readable images make it into the material, renumbered 1..N.
    assert body["result"]["material"] == (
        "## 图 1\n文字：\n内容：一张城市夜景\n\n"
        "## 图 2\n文字：第三张文字\n内容：书店一角"
    )


def test_heic_image_is_converted_to_jpeg_before_the_vision_call(
    start, fake_fetcher, fake_model
):
    heic = heic_payload()
    with start() as client:
        collect, files = collect_images(
            client,
            fake_fetcher,
            payloads=[heic, PNG, WEBP],
            content_types=["image/heic", "image/png", "image/webp"],
        )
        assert [item["filename"] for item in files] == [
            "01.heic",
            "02.png",
            "03.webp",
        ]
        fake_model.vision_replies = list(VISION_REPLIES)
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)
        body = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    assert [image["text"] for image in body["result"]["images"]] == [
        "第一张：周末散步",
        "",
        "第三张文字",
    ]
    urls = [
        request["json"]["messages"][1]["content"][1]["image_url"]["url"]
        for request in fake_model.vision_requests
    ]
    assert urls[0].startswith("data:image/jpeg;base64,")
    assert base64.b64decode(urls[0].split(",", 1)[1]).startswith(b"\xff\xd8\xff")
    # Supported formats within the size limit are passed through unchanged.
    assert urls[1].startswith("data:image/png;base64,")
    assert urls[2].startswith("data:image/webp;base64,")


def test_undecodable_image_is_marked_while_other_images_succeed(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, _ = collect_images(
            client,
            fake_fetcher,
            payloads=[b"not a heic image", JPEG, WEBP],
            content_types=["image/heic", "image/jpeg", "image/webp"],
        )
        fake_model.vision_replies = [VISION_REPLIES[0], VISION_REPLIES[2]]
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)
        body = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()

    assert job["status"] == "succeeded"
    images = body["result"]["images"]
    assert images[0]["error_code"] == "INVALID_IMAGE"
    assert "图片无法解码" in images[0]["error"]
    assert [image["text"] for image in images[1:]] == [
        "第一张：周末散步",
        "第三张文字",
    ]
    assert body["result"]["material"].startswith(
        "## 图 1\n文字：第一张：周末散步"
    )


def test_all_images_undecodable_fails_non_retryable(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, _ = collect_images(
            client,
            fake_fetcher,
            payloads=[b"bad-1", b"bad-2", b"bad-3"],
            content_types=["image/heic", "image/heic", "image/heic"],
        )
        job_id = submit_read(client, collect["id"]).json()["id"]
        job = wait_terminal(client, job_id)
        retry = client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH)

    assert job["status"] == "failed"
    assert job["error_code"] == "INVALID_IMAGE"
    assert job["retryable"] is False
    assert "所有图片都读取失败" in job["error"]
    assert retry.status_code == 409
    assert retry.json()["error_code"] == "JOB_NOT_RETRYABLE"


def test_missing_image_file_fails_job_non_retryable(
    start, fake_fetcher, fake_model
):
    fake_model.gate.clear()
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        job_id = submit_read(client, collect["id"]).json()["id"]

        deadline = time.monotonic() + 5.0
        while not fake_model.vision_requests and time.monotonic() < deadline:
            time.sleep(0.02)
        assert fake_model.vision_requests, "worker never reached the vision call"

        # Remove the second image's row while the job is mid-run.
        deleted = client.delete(
            f"/v1/jobs/{collect['id']}/files/{files[1]['id']}", headers=AUTH
        )
        assert deleted.status_code == 204, deleted.text

        fake_model.gate.set()
        job = wait_terminal(client, job_id)
        retry = client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH)

    assert job["status"] == "failed"
    assert job["stage"] == "failed"
    assert job["error_code"] == "FILE_NOT_FOUND"
    assert job["retryable"] is False
    assert "文件不存在" in job["error"]
    assert retry.status_code == 409
    assert retry.json()["error_code"] == "JOB_NOT_RETRYABLE"


def test_retry_after_vision_failure_rereads_every_image(
    start, fake_fetcher, fake_model
):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        fake_model.vision_mode = "500"
        job_id = submit_read(client, collect["id"]).json()["id"]
        failed = wait_terminal(client, job_id)
        assert failed["status"] == "failed"
        assert failed["error_code"] == "MODEL_UPSTREAM_ERROR"

        fake_model.vision_mode = None
        fake_model.vision_replies = list(VISION_REPLIES)
        retried = client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH)
        assert retried.status_code == 200, retried.text
        assert retried.json()["status"] == "queued"

        done = wait_terminal(client, job_id)
        assert done["status"] == "succeeded"
        result = client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).json()[
            "result"
        ]

    assert [image["file_id"] for image in result["images"]] == [
        item["id"] for item in files
    ]
    assert [image["text"] for image in result["images"]] == [
        "第一张：周末散步",
        "",
        "第三张文字",
    ]
    # All three images failed on the first run, then a full rerun of all three.
    assert len(fake_model.vision_requests) == 6


def test_unknown_source_job_is_404(start):
    with start() as client:
        response = submit_read(client, UNKNOWN_JOB_ID)

    assert response.status_code == 404
    assert response.json() == {
        "detail": "任务不存在",
        "error_code": "JOB_NOT_FOUND",
        "stage": "job",
    }


def test_unknown_file_id_is_404_file(start, fake_fetcher):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        response = submit_read(client, collect["id"], file_ids=[UNKNOWN_JOB_ID])

    assert response.status_code == 404
    assert response.json() == {
        "detail": "文件不存在",
        "error_code": "FILE_NOT_FOUND",
        "stage": "file",
    }


def test_file_from_another_job_is_404_file(start, fake_fetcher):
    with start() as client:
        first, _ = collect_images(client, fake_fetcher)
        second, second_files = collect_images(client, fake_fetcher)
        assert first["id"] != second["id"]
        response = submit_read(
            client, first["id"], file_ids=[second_files[0]["id"]]
        )

    assert response.status_code == 404
    assert response.json()["error_code"] == "FILE_NOT_FOUND"
    assert response.json()["stage"] == "file"


def test_source_job_not_succeeded_is_422(start, fake_model):
    fake_model.gate.clear()
    with start() as client:
        job_id = submit(client, [material("transcript", "说话人 1：等一下。")]).json()[
            "id"
        ]
        wait_for(client, job_id, lambda item: item["status"] == "running")

        response = submit_read(client, job_id)

        fake_model.gate.set()
        wait_terminal(client, job_id)

    assert response.status_code == 422
    assert response.json()["error_code"] == "INVALID_REQUEST"
    assert response.json()["stage"] == "validation"


def test_source_job_without_files_is_422(start, fake_fetcher):
    with start() as client:
        collect, files = collect_images(
            client,
            fake_fetcher,
            url=VIDEO_URL,
            page="video_origin.html",
            media=[],
            payloads=[],
            content_types=[],
        )
        assert files == []
        response = submit_read(client, collect["id"])

    assert response.status_code == 422
    assert response.json()["error_code"] == "INVALID_REQUEST"
    assert response.json()["stage"] == "validation"


def test_video_file_is_not_readable(start, fake_fetcher):
    with start() as client:
        collect, files = collect_images(
            client,
            fake_fetcher,
            url=LIVE_URL,
            page="live_photo.html",
            media=LIVE_MEDIA + [LIVE_VIDEO],
            payloads=[JPEG, AVIF, MP4],
            content_types=["image/jpeg", "image/avif", "video/mp4"],
        )
        video = next(item for item in files if item["content_type"] == "video/mp4")
        response = submit_read(client, collect["id"], file_ids=[video["id"]])

    assert response.status_code == 422
    assert response.json()["error_code"] == "INVALID_REQUEST"
    assert response.json()["stage"] == "validation"


def test_incomplete_listing_preserves_original_collection_and_missing_id(start, fake_fetcher):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        base = f"/v1/jobs/{collect['id']}"
        missing = files[1]["id"]
        assert client.delete(f"{base}/files/{missing}", headers=AUTH).status_code == 204

        original = client.get(f"{base}/result", headers=AUTH).json()["result"]["files"]
        current = client.get(f"{base}/files", headers=AUTH).json()
        required = [item["id"] for item in original]
        assert current["total"] == len(current["items"]) == 2
        assert set(required) - {item["id"] for item in current["items"]} == {missing}
        response = submit_read(client, collect["id"], file_ids=required)
        assert response.status_code == 404
        assert response.json()["error_code"] == "FILE_NOT_FOUND"


def test_deleted_images_leave_nothing_to_read(start, fake_fetcher):
    with start() as client:
        collect, files = collect_images(client, fake_fetcher)
        for item in files:
            deleted = client.delete(
                f"/v1/jobs/{collect['id']}/files/{item['id']}", headers=AUTH
            )
            assert deleted.status_code == 204

        response = submit_read(client, collect["id"])

    assert response.status_code == 422
    assert response.json()["error_code"] == "INVALID_REQUEST"
    assert response.json()["stage"] == "validation"


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "read_images"},
        {"kind": "read_images", "source_job_id": ""},
        {"kind": "read_images", "source_job_id": "   "},
        {"kind": "read_images", "source_job_id": "x", "file_ids": "not-a-list"},
        {"kind": "read_images", "source_job_id": "x", "file_ids": [1]},
        {"kind": "read_images", "source_job_id": "x", "extra": 1},
    ],
)
def test_read_images_request_validation_is_422(start, payload):
    with start() as client:
        response = client.post("/v1/jobs", headers=AUTH, json=payload)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error_code"] == "INVALID_REQUEST"
    assert body["stage"] == "validation"


def test_read_images_jobs_are_listed_by_kind(start, fake_fetcher, fake_model):
    with start() as client:
        collect, _ = collect_images(client, fake_fetcher)
        fake_model.vision_replies = list(VISION_REPLIES)
        job_id = submit_read(client, collect["id"]).json()["id"]
        wait_terminal(client, job_id)

        response = client.get("/v1/jobs?kind=read_images", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == job_id
    assert body["items"][0]["kind"] == "read_images"

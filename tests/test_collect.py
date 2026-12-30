"""HTTP tests for ``kind="collect"``: note metadata plus downloaded media."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import pytest

from brew.xhs.fetcher import FetchCause
from helpers import AUTH, wait_terminal

SAMPLES = Path(__file__).parent / "samples" / "xhs"

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
VIDEO_ORIGIN_ID = "68a1b2c3d4e5f60718293a4c"
MIXED_ID = "68a1b2c3d4e5f60718293a4e"
LIVE_ID = "68a1b2c3d4e5f60718293a4f"

IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
VIDEO_URL = (
    f"https://www.xiaohongshu.com/explore/{VIDEO_ORIGIN_ID}"
    "?xsec_token=TOKEN_ORIGIN&xsec_source=pc_share"
)
MIXED_URL = (
    f"https://www.xiaohongshu.com/explore/{MIXED_ID}"
    "?xsec_token=TOKEN_MIXED&xsec_source=pc_share"
)
LIVE_URL = (
    f"https://www.xiaohongshu.com/explore/{LIVE_ID}"
    "?xsec_token=TOKEN_LIVE&xsec_source=pc_share"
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
MIXED_MEDIA = [
    "https://sns-img-bd.xhscdn.com/notes/2026/11/26/night001",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/26/night002",
]
MIXED_COVER = "https://sns-img-bd.xhscdn.com/cover/2026/11/26/cover003"
MIXED_LIVE_VIDEO = "https://sns-video-bd.xhscdn.com/live-night-002"

JPEG = b"\xff\xd8\xff\xe0fake-jpeg-payload"
PNG = b"\x89PNG\r\n\x1a\nfake-png-payload"
WEBP = b"RIFF\x00\x00\x00\x00WEBPfake-webp-payload"
AVIF = b"\x00\x00\x00 ftypaviffake-avif-payload"
MP4 = b"\x00\x00\x00\x18ftypmp42fake-mp4-payload"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def submit_collect(client, url: str, *, headers=None):
    return client.post(
        "/v1/jobs",
        headers=headers if headers is not None else AUTH,
        json={"kind": "collect", "url": url},
    )


def run_collect(client, url: str, *, timeout: float = 5.0) -> tuple[dict, dict, dict]:
    """Submit a collect job, wait for it, and return job, result and file list."""
    response = submit_collect(client, url)
    assert response.status_code == 201, response.text
    job = wait_terminal(client, response.json()["id"], timeout=timeout)
    result = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH)
    files = client.get(f"/v1/jobs/{job['id']}/files", headers=AUTH)
    return job, result, files


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def assert_file_metadata(item: dict) -> None:
    assert set(item) == {
        "id",
        "filename",
        "content_type",
        "size_bytes",
        "sha256",
        "created_at",
        "download_url",
    }
    assert item["download_url"].startswith("/v1/jobs/")
    assert item["download_url"].endswith("/content")
    assert item["created_at"].endswith("+00:00")


def test_collect_image_note_returns_metadata_and_downloads_original_images(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    payloads = [JPEG, PNG, WEBP]
    for url, payload, content_type in zip(
        IMAGE_MEDIA, payloads, ["image/jpeg", "image/png", "image/webp"]
    ):
        fake_fetcher.add_bytes(url, payload, content_type=content_type)

    with start() as client:
        job, result, files = run_collect(client, IMAGE_URL)

        assert job["status"] == "succeeded"
        assert job["stage"] == "done"
        body = result.json()
        assert body["job_id"] == job["id"]
        assert body["kind"] == "collect"
        payload = body["result"]
        assert payload["note_id"] == IMAGE_ID
        assert payload["canonical_url"] == IMAGE_URL
        assert payload["kind"] == "image"
        assert payload["title"] == "周末散步"
        assert payload["desc"] == "沿着河边走了一圈 ] new Set([1]) 很好看"
        assert payload["author"] == "小林"
        assert payload["author_id"] == "5f1a2b3c4d5e6f708192a3b4"
        assert payload["published_at"] == "2025-11-24T16:00:00+00:00"
        assert payload["tags"] == ["散步", "城市", "生活记录"]
        assert payload["counts"] == {
            "liked": 1200,
            "collected": 34,
            "commented": 0,
            "shared": 0,
        }
        assert payload["video_url"] is None
        assert [item["filename"] for item in payload["files"]] == [
            "01.jpg",
            "02.png",
            "03.webp",
        ]
        assert [item["content_type"] for item in payload["files"]] == [
            "image/jpeg",
            "image/png",
            "image/webp",
        ]
        assert [item["size_bytes"] for item in payload["files"]] == [
            len(JPEG),
            len(PNG),
            len(WEBP),
        ]
        assert [item["sha256"] for item in payload["files"]] == [
            sha256(JPEG),
            sha256(PNG),
            sha256(WEBP),
        ]
        for item in payload["files"]:
            assert_file_metadata(item)
            assert str(item["id"]) in item["download_url"]

        listed = files.json()
        assert listed["total"] == 3
        assert listed["items"] == payload["files"]

    assert [call["url"] for call in fake_fetcher.page_calls] == [IMAGE_URL]
    assert sorted(call["url"] for call in fake_fetcher.byte_calls) == sorted(
        IMAGE_MEDIA
    )
    staging = settings.data_dir / "jobs" / job["id"]
    assert sorted(path.name for path in staging.iterdir()) == [
        "01.jpg",
        "02.png",
        "03.webp",
    ]
    assert (staging / "01.jpg").read_bytes() == JPEG
    assert (staging / "02.png").read_bytes() == PNG
    assert (staging / "03.webp").read_bytes() == WEBP


def test_collect_live_photo_downloads_image_and_its_video(start, fake_fetcher, settings):
    fake_fetcher.add_page(LIVE_URL, sample("live_photo.html"), final_url=LIVE_URL)
    fake_fetcher.add_bytes(LIVE_MEDIA[0], JPEG, content_type="image/jpeg")
    fake_fetcher.add_bytes(LIVE_MEDIA[1], AVIF, content_type="image/avif")
    fake_fetcher.add_bytes(LIVE_VIDEO, MP4, content_type="video/mp4")

    with start() as client:
        job, result, files = run_collect(client, LIVE_URL)

        assert job["status"] == "succeeded"
        payload = result.json()["result"]
        assert payload["kind"] == "image"
        assert payload["title"] == "会动的照片"
        assert payload["video_url"] is None
        assert [(item["filename"], item["content_type"]) for item in payload["files"]] == [
            ("01.jpg", "image/jpeg"),
            ("02.avif", "image/avif"),
            ("02-live.mp4", "video/mp4"),
        ]
        assert [item["size_bytes"] for item in payload["files"]] == [
            len(JPEG),
            len(AVIF),
            len(MP4),
        ]
        assert files.json()["items"] == payload["files"]

    assert sorted(call["url"] for call in fake_fetcher.byte_calls) == sorted(
        [LIVE_MEDIA[0], LIVE_MEDIA[1], LIVE_VIDEO]
    )
    staging = settings.data_dir / "jobs" / job["id"]
    assert (staging / "02-live.mp4").read_bytes() == MP4


def test_collect_mixed_note_downloads_images_but_not_the_cover(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(MIXED_URL, sample("mixed_note.html"), final_url=MIXED_URL)
    fake_fetcher.add_bytes(MIXED_MEDIA[0], JPEG, content_type="image/jpeg")
    fake_fetcher.add_bytes(MIXED_MEDIA[1], PNG, content_type="image/png")
    fake_fetcher.add_bytes(MIXED_LIVE_VIDEO, MP4, content_type="video/mp4")

    with start() as client:
        job, result, files = run_collect(client, MIXED_URL)

        assert job["status"] == "succeeded"
        payload = result.json()["result"]
        assert payload["kind"] == "mixed"
        assert payload["title"] == "城市夜景合集"
        assert payload["video_url"] == "https://sns-video-bd.xhscdn.com/mixed-1080-backup"
        assert [(item["filename"], item["content_type"]) for item in payload["files"]] == [
            ("01.jpg", "image/jpeg"),
            ("02.png", "image/png"),
            ("02-live.mp4", "video/mp4"),
        ]
        assert files.json()["total"] == 3

    fetched = [call["url"] for call in fake_fetcher.byte_calls]
    assert sorted(fetched) == sorted(
        [MIXED_MEDIA[0], MIXED_MEDIA[1], MIXED_LIVE_VIDEO]
    )
    assert MIXED_COVER not in fetched
    staging = settings.data_dir / "jobs" / job["id"]
    assert sorted(path.name for path in staging.iterdir()) == [
        "01.jpg",
        "02-live.mp4",
        "02.png",
    ]


def test_collect_pure_video_returns_metadata_without_files(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(VIDEO_URL, sample("video_origin.html"), final_url=VIDEO_URL)

    with start() as client:
        job, result, files = run_collect(client, VIDEO_URL)

        assert job["status"] == "succeeded"
        payload = result.json()["result"]
        assert payload["kind"] == "video"
        assert payload["title"] == "海边日落"
        assert payload["video_url"] == "https://sns-video-bd.xhscdn.com/pre_post/abc123"
        assert payload["files"] == []
        assert files.json() == {"items": [], "total": 0}

    assert fake_fetcher.byte_calls == []
    assert not (settings.data_dir / "jobs" / job["id"]).exists()


def test_collect_unknown_content_type_gets_bin_extension(start, fake_fetcher):
    fake_fetcher.add_page(LIVE_URL, sample("live_photo.html"), final_url=LIVE_URL)
    fake_fetcher.add_bytes(LIVE_MEDIA[0], JPEG, content_type=None)
    fake_fetcher.add_bytes(LIVE_MEDIA[1], AVIF, content_type="image/avif")
    fake_fetcher.add_bytes(LIVE_VIDEO, MP4, content_type="video/mp4")

    with start() as client:
        job, result, _ = run_collect(client, LIVE_URL)

        assert job["status"] == "succeeded"
        names = [item["filename"] for item in result.json()["result"]["files"]]
        assert names == ["01.bin", "02.avif", "02-live.mp4"]


ALBUM_ID = "68a1b2c3d4e5f60718293a51"
ALBUM_URL = (
    f"https://www.xiaohongshu.com/explore/{ALBUM_ID}"
    "?xsec_token=TOKEN_ALBUM&xsec_source=pc_share"
)
ALBUM_MEDIA = [
    f"https://sns-img-bd.xhscdn.com/notes/2026/11/27/album{index:03d}"
    for index in range(1, 7)
]


def test_media_downloads_run_concurrently_but_are_capped_at_four(
    start, fake_fetcher
):
    fake_fetcher.add_page(ALBUM_URL, sample("album_note.html"), final_url=ALBUM_URL)
    for url in ALBUM_MEDIA:
        fake_fetcher.add_bytes(url, JPEG, content_type="image/jpeg")
    fake_fetcher.delay = 0.05

    with start() as client:
        job, result, files = run_collect(client, ALBUM_URL)

        assert job["status"] == "succeeded"
        assert files.json()["total"] == 6

    assert fake_fetcher.max_active_bytes == 4


@pytest.mark.parametrize(
    ("mode", "error_code"),
    [("timeout", "DOWNLOAD_TIMEOUT"), ("network", "DOWNLOAD_NETWORK_ERROR")],
)
def test_download_failure_is_retryable_and_retry_recovers_without_duplicates(
    start, fake_fetcher, settings, mode, error_code
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    for url, payload, content_type in zip(
        IMAGE_MEDIA, [JPEG, PNG, WEBP], ["image/jpeg", "image/png", "image/webp"]
    ):
        fake_fetcher.add_bytes(url, payload, content_type=content_type)

    with start() as client:
        fake_fetcher.byte_mode = mode
        created = submit_collect(client, IMAGE_URL)
        job_id = created.json()["id"]
        failed = wait_terminal(client, job_id)

        assert failed["status"] == "failed"
        assert failed["error_code"] == error_code
        assert failed["retryable"] is True
        assert (
            client.get(f"/v1/jobs/{job_id}/result", headers=AUTH).status_code
            == 409
        )
        assert client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json() == {
            "items": [],
            "total": 0,
        }

        fake_fetcher.byte_mode = None
        retried = client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH)

        assert retried.status_code == 200, retried.text
        assert retried.json()["status"] == "queued"

        succeeded = wait_terminal(client, job_id)
        assert succeeded["status"] == "succeeded"
        files = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json()
        assert files["total"] == 3
        assert [item["filename"] for item in files["items"]] == [
            "01.jpg",
            "02.png",
            "03.webp",
        ]

    staging = settings.data_dir / "jobs" / job_id
    assert sorted(path.name for path in staging.iterdir()) == [
        "01.jpg",
        "02.png",
        "03.webp",
    ]
    assert len(fake_fetcher.page_calls) == 2
    assert len(fake_fetcher.byte_calls) == 6


def test_partial_download_failure_writes_no_records_and_retry_is_idempotent(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    for url, payload, content_type in zip(
        IMAGE_MEDIA, [JPEG, PNG, WEBP], ["image/jpeg", "image/png", "image/webp"]
    ):
        fake_fetcher.add_bytes(url, payload, content_type=content_type)
    fake_fetcher.fail_bytes[IMAGE_MEDIA[1]] = "network"

    with start() as client:
        job_id = submit_collect(client, IMAGE_URL).json()["id"]
        failed = wait_terminal(client, job_id)
        assert failed["status"] == "failed"
        assert failed["error_code"] == "DOWNLOAD_NETWORK_ERROR"
        assert client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json() == {
            "items": [],
            "total": 0,
        }

        fake_fetcher.fail_bytes.clear()
        assert (
            client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH).status_code
            == 200
        )
        succeeded = wait_terminal(client, job_id)
        assert succeeded["status"] == "succeeded"

        files = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json()
        assert files["total"] == 3

    staging = settings.data_dir / "jobs" / job_id
    assert sorted(path.name for path in staging.iterdir()) == [
        "01.jpg",
        "02.png",
        "03.webp",
    ]


def test_media_download_failure_warns_with_stage_and_curl_cause(
    start, fake_fetcher, caplog
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    for url, payload, content_type in zip(
        IMAGE_MEDIA, [JPEG, PNG, WEBP], ["image/jpeg", "image/png", "image/webp"]
    ):
        fake_fetcher.add_bytes(url, payload, content_type=content_type)
    fake_fetcher.byte_mode = "network"
    fake_fetcher.failure_cause = FetchCause(
        "ConnectionError", 56, "curl: (56) Recv failure: Connection was reset"
    )

    with caplog.at_level(logging.WARNING, logger="brew.collect"):
        with start() as client:
            job, _, _ = run_collect(client, IMAGE_URL)

    assert job["status"] == "failed"
    assert job["error_code"] == "DOWNLOAD_NETWORK_ERROR"
    warnings = [r for r in caplog.records if r.name == "brew.collect"]
    assert len(warnings) == 3
    text = caplog.text
    assert "stage=download" in text
    assert "exception=FetchNetworkError" in text
    assert "curl_code=56" in text
    assert "Recv failure: Connection was reset" in text
    assert "elapsed_ms=" in text
    assert "sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111" in text


def test_media_failure_keeps_the_query_string_out_of_logs_and_details(
    start, fake_fetcher, caplog
):
    token_secret = "MEDIA_TOKEN_SECRET"
    sig_secret = "MEDIA_SIG_SECRET"
    media_url = (
        "https://sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111"
        f"?xsec_token={token_secret}&sig={sig_secret}"
    )
    html = sample("image_note.html").replace(
        "notes/2026/11/25/aaa111",
        f"notes/2026/11/25/aaa111?xsec_token={token_secret}&sig={sig_secret}",
    )
    fake_fetcher.add_page(IMAGE_URL, html, final_url=IMAGE_URL)
    for url, payload, content_type in zip(
        IMAGE_MEDIA, [JPEG, PNG, WEBP], ["image/jpeg", "image/png", "image/webp"]
    ):
        fake_fetcher.add_bytes(url, payload, content_type=content_type)
    fake_fetcher.fail_bytes[media_url] = "network"
    fake_fetcher.failure_cause = FetchCause(
        "ConnectionError", 56, "curl: (56) Recv failure: Connection was reset"
    )

    with caplog.at_level(logging.WARNING):
        with start() as client:
            job, _, _ = run_collect(client, IMAGE_URL)

    assert job["status"] == "failed"
    assert job["error_code"] == "DOWNLOAD_NETWORK_ERROR"
    assert "sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111" in job["error"]
    assert "xsec_token" not in job["error"]
    assert token_secret not in job["error"]
    assert sig_secret not in job["error"]
    assert "xsec_token" not in caplog.text
    assert token_secret not in caplog.text
    assert sig_secret not in caplog.text


@pytest.mark.parametrize(
    ("url", "error_code"),
    [
        ("https://example.com/explore/68a1b2c3d4e5f60718293a4b", "INVALID_URL"),
        (
            "https://www.xiaohongshu.com/user/profile/5f1a2b3c4d5e6f708192a3b4",
            "UNSUPPORTED_URL",
        ),
    ],
)
def test_collect_url_errors_fail_the_job_without_retry(
    start, fake_fetcher, url, error_code
):
    with start() as client:
        job_id = submit_collect(client, url).json()["id"]
        failed = wait_terminal(client, job_id)

        assert failed["status"] == "failed"
        assert failed["error_code"] == error_code
        assert failed["retryable"] is False
        assert (
            client.post(f"/v1/jobs/{job_id}/retry", headers=AUTH).status_code
            == 409
        )

    assert fake_fetcher.calls == []


def test_collect_login_page_fails_retryably_with_login_required(
    start, fake_fetcher
):
    login_url = (
        "https://www.xiaohongshu.com/website-login"
        f"?redirectPath=%2Fexplore%2F{IMAGE_ID}"
    )
    fake_fetcher.add_page(IMAGE_URL, sample("login.html"), final_url=login_url)
    fake_fetcher.add_page("https://www.xiaohongshu.com/", "<html></html>")

    with start() as client:
        job_id = submit_collect(client, IMAGE_URL).json()["id"]
        failed = wait_terminal(client, job_id)

        assert failed["status"] == "failed"
        assert failed["error_code"] == "VIDEO_LOGIN_REQUIRED"
        assert failed["retryable"] is True

    assert fake_fetcher.byte_calls == []
    assert [call["url"] for call in fake_fetcher.page_calls] == [
        IMAGE_URL,
        "https://www.xiaohongshu.com/",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "collect"},
        {"kind": "collect", "url": ""},
        {"kind": "collect", "url": "   "},
        {"kind": "collect", "url": "https://www.xiaohongshu.com/explore/x", "extra": 1},
    ],
)
def test_collect_request_validation_is_422(start, payload):
    with start() as client:
        response = client.post("/v1/jobs", headers=AUTH, json=payload)

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error_code"] == "INVALID_REQUEST"
    assert body["stage"] == "validation"


def test_collect_jobs_are_listed_by_kind(start, fake_fetcher):
    fake_fetcher.add_page(VIDEO_URL, sample("video_origin.html"), final_url=VIDEO_URL)

    with start() as client:
        job, _, _ = run_collect(client, VIDEO_URL)

        response = client.get("/v1/jobs?kind=collect", headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == job["id"]
    assert body["items"][0]["kind"] == "collect"




def test_collect_rejects_redirect_to_another_note_before_download(start, fake_fetcher):
    fake_fetcher.add_page(VIDEO_URL, sample("image_note.html"), final_url=IMAGE_URL)
    with start() as client:
        job, _, _ = run_collect(client, VIDEO_URL)

    assert job["status"] == "failed"
    assert job["error_code"] == "UNSUPPORTED_URL"
    assert not job["retryable"]
    assert fake_fetcher.byte_calls == []

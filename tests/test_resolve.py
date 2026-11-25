"""HTTP tests for ``POST /v1/resolve`` against local XHS sample pages."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from helpers import AUTH

SAMPLES = Path(__file__).parent / "samples" / "xhs"

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
VIDEO_ORIGIN_ID = "68a1b2c3d4e5f60718293a4c"
VIDEO_STREAM_ID = "68a1b2c3d4e5f60718293a4d"
MIXED_ID = "68a1b2c3d4e5f60718293a4e"
LIVE_ID = "68a1b2c3d4e5f60718293a4f"
REDNOTE_ID = "68a1b2c3d4e5f60718293a50"

IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
VIDEO_ORIGIN_URL = (
    f"https://www.xiaohongshu.com/explore/{VIDEO_ORIGIN_ID}"
    "?xsec_token=TOKEN_ORIGIN&xsec_source=pc_share"
)
VIDEO_STREAM_URL = (
    f"https://www.xiaohongshu.com/explore/{VIDEO_STREAM_ID}"
    "?xsec_token=TOKEN_STREAM&xsec_source=pc_share"
)
MIXED_URL = (
    f"https://www.xiaohongshu.com/explore/{MIXED_ID}"
    "?xsec_token=TOKEN_MIXED&xsec_source=pc_share"
)
LIVE_URL = (
    f"https://www.xiaohongshu.com/explore/{LIVE_ID}"
    "?xsec_token=TOKEN_LIVE&xsec_source=pc_share"
)
REDNOTE_URL = (
    f"https://www.rednote.com/explore/{REDNOTE_ID}"
    "?xsec_token=TOKEN_REDNOTE&xsec_source=pc_share"
)


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def resolve(client, url: str, *, headers=None):
    return client.post(
        "/v1/resolve", headers=headers if headers is not None else AUTH, json={"url": url}
    )


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"detail", "error_code", "stage"}
    assert body["error_code"] == code
    assert body["stage"] == "resolve"
    assert body["detail"]
    return body


def test_resolve_image_note_from_long_url_with_xsec_token(start, fake_fetcher):
    fake_fetcher.add_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "platform": "xiaohongshu",
        "kind": "image",
        "canonical_url": IMAGE_URL,
        "title": "周末散步",
        "author": "小林",
        "published_at": "2025-11-24T16:00:00+00:00",
        "tags": ["散步", "城市", "生活记录"],
        "counts": {
            "liked": 1200,
            "collected": 34,
            "commented": 0,
            "shared": 0,
        },
        "video_url": None,
    }
    assert [call["url"] for call in fake_fetcher.page_calls] == [IMAGE_URL]
    assert fake_fetcher.page_calls[0]["cookie"] is None


def test_resolve_short_link_follows_redirect_with_single_page_request(
    start, fake_fetcher
):
    short = "https://xhslink.com/aBcDeF"
    final = (
        f"https://www.xiaohongshu.com/discovery/item/{IMAGE_ID}"
        "?xsec_token=SHORT_TOKEN&xsec_source=app_share"
    )
    fake_fetcher.add_page(short, sample("image_note.html"), final_url=final)

    with start() as client:
        response = resolve(client, short)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["canonical_url"] == final
    assert body["kind"] == "image"
    assert body["title"] == "周末散步"
    assert [call["url"] for call in fake_fetcher.page_calls] == [short]


def test_resolve_xhslink_cn_short_link(start, fake_fetcher):
    short = "https://xhslink.cn/zyxwvu"
    final = (
        f"https://www.xiaohongshu.com/explore/{VIDEO_ORIGIN_ID}"
        "?xsec_token=CN_TOKEN&xsec_source=app_share"
    )
    fake_fetcher.add_page(short, sample("video_origin.html"), final_url=final)

    with start() as client:
        response = resolve(client, short)

    assert response.status_code == 200, response.text
    assert response.json()["canonical_url"] == final
    assert response.json()["video_url"] == (
        "https://sns-video-bd.xhscdn.com/pre_post/abc123"
    )


@pytest.mark.parametrize(
    "url",
    [
        (
            "https://www.xiaohongshu.com/discovery/item/"
            f"{IMAGE_ID}?xsec_token=DISCOVERY_TOKEN&xsec_source=pc_share"
        ),
        (
            "https://www.xiaohongshu.com/user/profile/"
            f"5f1a2b3c4d5e6f708192a3b4/{IMAGE_ID}?xsec_token=PROFILE_TOKEN"
        ),
    ],
)
def test_resolve_other_supported_note_paths(start, fake_fetcher, url):
    fake_fetcher.add_page(url, sample("image_note.html"), final_url=url)

    with start() as client:
        response = resolve(client, url)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["canonical_url"] == url
    assert body["title"] == "周末散步"
    assert [call["url"] for call in fake_fetcher.page_calls] == [url]


def test_resolve_rednote_explore_url(start, fake_fetcher):
    fake_fetcher.add_page(
        REDNOTE_URL, sample("rednote_explore.html"), final_url=REDNOTE_URL
    )
    with start() as client:
        response = resolve(client, REDNOTE_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "platform": "xiaohongshu",
        "kind": "image",
        "canonical_url": REDNOTE_URL,
        "title": "红笔记",
        "author": "小红",
        "published_at": "2025-11-30T10:53:20+00:00",
        "tags": ["红笔记"],
        "counts": {"liked": 3, "collected": 2, "commented": 1, "shared": 0},
        "video_url": None,
    }
    assert [call["url"] for call in fake_fetcher.page_calls] == [REDNOTE_URL]


def test_resolve_video_note_prefers_origin_video_key(start, fake_fetcher):
    fake_fetcher.add_page(
        VIDEO_ORIGIN_URL, sample("video_origin.html"), final_url=VIDEO_ORIGIN_URL
    )
    with start() as client:
        response = resolve(client, VIDEO_ORIGIN_URL)

    assert response.status_code == 200, response.text
    assert response.json() == {
        "platform": "xiaohongshu",
        "kind": "video",
        "canonical_url": VIDEO_ORIGIN_URL,
        "title": "海边日落",
        "author": "阿海",
        "published_at": "2025-11-25T19:46:40+00:00",
        "tags": ["日落", "视频"],
        "counts": {"liked": 56, "collected": 7, "commented": 2, "shared": 1},
        "video_url": "https://sns-video-bd.xhscdn.com/pre_post/abc123",
    }


def test_resolve_video_note_falls_back_to_highest_resolution_stream(
    start, fake_fetcher
):
    fake_fetcher.add_page(
        VIDEO_STREAM_URL, sample("video_stream.html"), final_url=VIDEO_STREAM_URL
    )
    with start() as client:
        response = resolve(client, VIDEO_STREAM_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "video"
    assert body["title"] == "山顶延时"
    assert body["counts"] == {
        "liked": 9,
        "collected": 1,
        "commented": 0,
        "shared": 0,
    }
    assert body["video_url"] == "https://sns-video-bd.xhscdn.com/av1-1920-backup"


def test_resolve_video_album_is_mixed(start, fake_fetcher):
    fake_fetcher.add_page(MIXED_URL, sample("mixed_note.html"), final_url=MIXED_URL)
    with start() as client:
        response = resolve(client, MIXED_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "mixed"
    assert body["title"] == "城市夜景合集"
    assert body["author"] == "小夜"
    assert body["tags"] == ["夜景", "摄影"]
    assert body["counts"] == {
        "liked": 88,
        "collected": 12,
        "commented": 6,
        "shared": 2,
    }
    assert body["video_url"] == (
        "https://sns-video-bd.xhscdn.com/mixed-1080-backup"
    )


def test_resolve_live_photo_note_is_image(start, fake_fetcher):
    fake_fetcher.add_page(LIVE_URL, sample("live_photo.html"), final_url=LIVE_URL)
    with start() as client:
        response = resolve(client, LIVE_URL)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "image"
    assert body["title"] == "会动的照片"
    assert body["video_url"] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.xiaohongshu.com/user/profile/5f1a2b3c4d5e6f708192a3b4",
        "https://www.xiaohongshu.com/",
        "https://www.xiaohongshu.com/collection/123456",
        "https://www.rednote.com/board/123456",
        "https://www.xiaohongshu.com/search_result?keyword=abc",
    ],
)
def test_non_note_links_are_unsupported_without_fetching(
    start, fake_fetcher, url
):
    with start() as client:
        response = resolve(client, url)

    assert_error(response, 400, "UNSUPPORTED_URL")
    assert fake_fetcher.calls == []


@pytest.mark.parametrize(
    "url",
    [
        "hello world",
        "https://example.com/explore/68a1b2c3d4e5f60718293a4b",
        "https://xhslink.com/",
        "ftp://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b",
    ],
)
def test_invalid_links_are_rejected_without_fetching(start, fake_fetcher, url):
    with start() as client:
        response = resolve(client, url)

    assert_error(response, 400, "INVALID_URL")
    assert fake_fetcher.calls == []


def test_short_link_to_profile_is_unsupported_after_one_request(
    start, fake_fetcher
):
    short = "https://xhslink.com/profile1"
    final = "https://www.xiaohongshu.com/user/profile/5f1a2b3c4d5e6f708192a3b4"
    fake_fetcher.add_page(short, sample("profile.html"), final_url=final)

    with start() as client:
        response = resolve(client, short)

    assert_error(response, 400, "UNSUPPORTED_URL")
    assert len(fake_fetcher.page_calls) == 1


def test_short_link_to_collection_is_unsupported_after_one_request(
    start, fake_fetcher
):
    short = "https://xhslink.cn/collection1"
    final = "https://www.xiaohongshu.com/collection/123456"
    fake_fetcher.add_page(short, sample("collection.html"), final_url=final)

    with start() as client:
        response = resolve(client, short)

    assert_error(response, 400, "UNSUPPORTED_URL")
    assert len(fake_fetcher.page_calls) == 1


def test_login_page_returns_video_login_required_when_no_guest_cookie(
    start, fake_fetcher
):
    login_url = (
        "https://www.xiaohongshu.com/website-login"
        "?redirectPath=%2Fexplore%2F68a1b2c3d4e5f60718293a4b"
    )
    fake_fetcher.add_page(
        IMAGE_URL, sample("login.html"), final_url=login_url
    )
    fake_fetcher.add_page("https://www.xiaohongshu.com/", "<html></html>")

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, 502, "VIDEO_LOGIN_REQUIRED")
    assert [call["url"] for call in fake_fetcher.page_calls] == [
        IMAGE_URL,
        "https://www.xiaohongshu.com/",
    ]


def test_verification_page_only_upgrades_once(start, fake_fetcher):
    fake_fetcher.add_page(
        IMAGE_URL, sample("verify.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        "https://www.xiaohongshu.com/",
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("verify.html"), final_url=IMAGE_URL
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, 502, "VIDEO_LOGIN_REQUIRED")
    assert [call["url"] for call in fake_fetcher.page_calls] == [
        IMAGE_URL,
        "https://www.xiaohongshu.com/",
        IMAGE_URL,
    ]


@pytest.mark.parametrize(
    ("mode", "status", "code"),
    [
        ("timeout", 504, "DOWNLOAD_TIMEOUT"),
        ("network", 502, "DOWNLOAD_NETWORK_ERROR"),
    ],
)
def test_fetch_failures_map_to_retryable_codes_without_retry(
    start, fake_fetcher, mode, status, code
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = mode

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, status, code)
    assert len(fake_fetcher.page_calls) == 1


def test_upstream_http_error_maps_to_network_error(start, fake_fetcher):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.status_code = 500

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    assert len(fake_fetcher.page_calls) == 1


def test_consecutive_page_requests_are_spaced(start, settings, fake_fetcher):
    second_url = IMAGE_URL.replace("TOKEN_IMAGE", "TOKEN_IMAGE_2")
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.add_page(
        second_url, sample("image_note.html"), final_url=second_url
    )
    rate_settings = replace(settings, xhs_min_interval=0.25)

    with start(app_settings=rate_settings) as client:
        first = resolve(client, IMAGE_URL)
        second = resolve(client, second_url)

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    times = [call["time"] for call in fake_fetcher.page_calls]
    assert len(times) == 2
    assert times[1] - times[0] >= 0.24


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        (None, "AUTH_REQUIRED"),
        ({"Authorization": "Bearer wrong-token"}, "AUTH_INVALID_TOKEN"),
    ],
)
def test_resolve_requires_a_valid_bearer_token(start, headers, code):
    with start() as client:
        response = client.post(
            "/v1/resolve", headers=headers, json={"url": IMAGE_URL}
        )

    assert response.status_code == 401, response.text
    body = response.json()
    assert body["error_code"] == code
    assert body["stage"] == "auth"
    assert response.headers["www-authenticate"] == "Bearer"

"""Cookie acquisition, upload and hot reload for Xiaohongshu requests (#9)."""

from __future__ import annotations

from pathlib import Path

import pytest

from fakes import FakeFetcher
from helpers import AUTH, wait_terminal

SAMPLES = Path(__file__).parent / "samples" / "xhs"

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
VIDEO_ID = "68a1b2c3d4e5f60718293a4c"
VIDEO_URL = (
    f"https://www.xiaohongshu.com/explore/{VIDEO_ID}"
    "?xsec_token=TOKEN_VIDEO&xsec_source=pc_share"
)
REDNOTE_ID = "68a1b2c3d4e5f60718293a50"
REDNOTE_URL = (
    f"https://www.rednote.com/explore/{REDNOTE_ID}"
    "?xsec_token=TOKEN_REDNOTE&xsec_source=pc_share"
)

XHS_HOMEPAGE = "https://www.xiaohongshu.com/"
REDNOTE_HOMEPAGE = "https://www.rednote.com/"

UPLOADED_COOKIE = "a1=uploaded-a1; web_session=uploaded-session"
GUEST_COOKIE = "a1=guest-a1; web_session=guest-session"
FRESH_GUEST_COOKIE = "a1=fresh-a1; web_session=fresh-session"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def seed_cookie(
    settings, cookie: str, *, source: str = "uploaded", updated_at: str = "2026-11-01T00:00:00+00:00"
) -> None:
    settings.cookie_file.parent.mkdir(parents=True, exist_ok=True)
    settings.cookie_file.write_text(
        f"# source={source}\n# updated_at={updated_at}\n{cookie}\n",
        encoding="utf-8",
        newline="\n",
    )


def read_cookie_file(settings) -> str:
    return settings.cookie_file.read_text(encoding="utf-8")


def resolve(client, url: str):
    return client.post("/v1/resolve", headers=AUTH, json={"url": url})


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["error_code"] == code
    assert body["stage"] == "resolve"
    return body


def test_resolve_uses_cookie_from_the_cookie_file(start, fake_fetcher, settings):
    seed_cookie(settings, UPLOADED_COOKIE)
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert response.json()["title"] == "周末散步"
    assert len(fake_fetcher.page_calls) == 1
    assert fake_fetcher.page_calls[0]["cookie"] == UPLOADED_COOKIE


def test_success_without_cookie_never_requests_the_homepage(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert [call["url"] for call in fake_fetcher.page_calls] == [IMAGE_URL]
    assert fake_fetcher.page_calls[0]["cookie"] is None
    assert not settings.cookie_file.exists()


def test_blocked_page_acquires_guest_cookie_and_retries_once(
    start, fake_fetcher, settings
):
    login_url = (
        "https://www.xiaohongshu.com/website-login"
        f"?redirectPath=%2Fexplore%2F{IMAGE_ID}"
    )
    fake_fetcher.add_page(
        IMAGE_URL, sample("login.html"), final_url=login_url
    )
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html><body>home</body></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert response.json()["title"] == "周末散步"
    calls = fake_fetcher.page_calls
    assert [call["url"] for call in calls] == [
        IMAGE_URL,
        XHS_HOMEPAGE,
        IMAGE_URL,
    ]
    assert [call["cookie"] for call in calls] == [None, None, GUEST_COOKIE]
    text = read_cookie_file(settings)
    assert text.startswith("# source=guest\n")
    assert "# updated_at=" in text
    assert text.endswith(GUEST_COOKIE + "\n")


def test_page_without_usable_state_acquires_guest_cookie(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(
        IMAGE_URL,
        "<html><head><title>小红书</title></head><body></body></html>",
        final_url=IMAGE_URL,
    )
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert [call["cookie"] for call in fake_fetcher.page_calls] == [
        None,
        None,
        GUEST_COOKIE,
    ]
    assert read_cookie_file(settings).startswith("# source=guest\n")


def test_stale_guest_cookie_is_refreshed_once(start, fake_fetcher, settings):
    seed_cookie(settings, "a1=stale-a1; web_session=stale-session", source="guest")
    fake_fetcher.add_page(
        IMAGE_URL, sample("verify.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "fresh-a1", "web_session": "fresh-session"},
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert [call["cookie"] for call in fake_fetcher.page_calls] == [
        "a1=stale-a1; web_session=stale-session",
        None,
        FRESH_GUEST_COOKIE,
    ]
    text = read_cookie_file(settings)
    assert text.startswith("# source=guest\n")
    assert text.endswith(FRESH_GUEST_COOKIE + "\n")


def test_refreshed_guest_cookie_still_blocked_fails_without_more_rounds(
    start, fake_fetcher, settings
):
    seed_cookie(settings, "a1=stale-a1; web_session=stale-session", source="guest")
    fake_fetcher.add_page(
        IMAGE_URL, sample("login.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("verify.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "fresh-a1", "web_session": "fresh-session"},
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, 502, "VIDEO_LOGIN_REQUIRED")
    assert [call["url"] for call in fake_fetcher.page_calls] == [
        IMAGE_URL,
        XHS_HOMEPAGE,
        IMAGE_URL,
    ]
    # The freshly acquired guest cookie is kept even though the retry failed.
    assert read_cookie_file(settings).endswith(FRESH_GUEST_COOKIE + "\n")


def test_blocked_uploaded_cookie_is_not_refetched_or_overwritten(
    start, fake_fetcher, settings
):
    seed_cookie(settings, UPLOADED_COOKIE)
    before = read_cookie_file(settings)
    fake_fetcher.add_page(
        IMAGE_URL, sample("verify.html"), final_url=IMAGE_URL
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)

    assert_error(response, 502, "VIDEO_LOGIN_REQUIRED")
    assert [call["url"] for call in fake_fetcher.page_calls] == [IMAGE_URL]
    assert fake_fetcher.page_calls[0]["cookie"] == UPLOADED_COOKIE
    assert read_cookie_file(settings) == before


def test_rednote_block_acquires_guest_cookie_from_rednote_homepage(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(
        REDNOTE_URL, sample("verify.html"), final_url=REDNOTE_URL
    )
    fake_fetcher.add_next_page(
        REDNOTE_URL, sample("rednote_explore.html"), final_url=REDNOTE_URL
    )
    fake_fetcher.add_page(
        REDNOTE_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        response = resolve(client, REDNOTE_URL)

    assert response.status_code == 200, response.text
    assert response.json()["title"] == "红笔记"
    assert [call["url"] for call in fake_fetcher.page_calls] == [
        REDNOTE_URL,
        REDNOTE_HOMEPAGE,
        REDNOTE_URL,
    ]
    assert read_cookie_file(settings).startswith("# source=guest\n")


def test_uploaded_cookie_takes_effect_without_restart(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)

    with start() as client:
        upload = client.put(
            "/v1/xiaohongshu/cookies",
            headers=AUTH,
            json={"cookie": UPLOADED_COOKIE},
        )
        assert upload.status_code == 204, upload.text
        assert upload.content == b""

        health = client.get("/v1/health", headers=AUTH).json()
        assert health["xiaohongshu"] == {"cookie": "uploaded"}

        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert fake_fetcher.page_calls[0]["cookie"] == UPLOADED_COOKIE
    text = read_cookie_file(settings)
    assert text.startswith("# source=uploaded\n")
    assert "# updated_at=" in text
    assert text.endswith(UPLOADED_COOKIE + "\n")


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"cookie": ""},
        {"cookie": " \t\r\n "},
        {"cookie": None},
        {"cookie": "a" * (64 * 1024 + 1)},
        {"cookie": "好" * 25000},
        {"cookie": "a1=1\nweb_session=2"},
        {"cookie": "a1=1", "source": "uploaded"},
    ],
)
def test_upload_rejects_invalid_payloads(start, settings, payload):
    with start() as client:
        response = client.put(
            "/v1/xiaohongshu/cookies", headers=AUTH, json=payload
        )

    assert response.status_code == 422, response.text
    body = response.json()
    assert body["error_code"] == "INVALID_REQUEST"
    assert body["stage"] == "validation"
    assert body["detail"]
    assert not settings.cookie_file.exists()


def test_upload_rejects_a_missing_body(start, settings):
    with start() as client:
        response = client.put("/v1/xiaohongshu/cookies", headers=AUTH)

    assert response.status_code == 422, response.text
    assert response.json()["error_code"] == "INVALID_REQUEST"
    assert not settings.cookie_file.exists()


def test_upload_accepts_a_cookie_at_the_64_kib_boundary(start, settings):
    cookie = "a1=" + "a" * (64 * 1024 - 3)

    with start() as client:
        response = client.put(
            "/v1/xiaohongshu/cookies", headers=AUTH, json={"cookie": cookie}
        )

    assert response.status_code == 204, response.text
    assert read_cookie_file(settings).endswith(cookie + "\n")


def test_cookie_contents_cannot_be_read_back(start, settings):
    seed_cookie(settings, "a1=super-secret-a1; web_session=super-secret-session")

    with start() as client:
        response = client.get("/v1/xiaohongshu/cookies", headers=AUTH)
        assert response.status_code == 405, response.text
        assert response.json()["error_code"] == "METHOD_NOT_ALLOWED"
        assert "super-secret" not in response.text

        health = client.get("/v1/health", headers=AUTH)
        assert health.status_code == 200, health.text
        assert health.json()["xiaohongshu"] == {"cookie": "uploaded"}
        assert "super-secret" not in health.text


def test_cookie_file_is_reloaded_between_requests(start, fake_fetcher, settings):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )

    with start() as client:
        first = resolve(client, IMAGE_URL)
        assert first.status_code == 200, first.text
        assert fake_fetcher.page_calls[0]["cookie"] is None

        seed_cookie(settings, UPLOADED_COOKIE)
        second = resolve(client, IMAGE_URL)

    assert second.status_code == 200, second.text
    assert fake_fetcher.page_calls[1]["cookie"] == UPLOADED_COOKIE


def test_health_reports_guest_after_automatic_acquisition(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(IMAGE_URL, sample("login.html"), final_url=IMAGE_URL)
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        response = resolve(client, IMAGE_URL)
        assert response.status_code == 200, response.text
        health = client.get("/v1/health", headers=AUTH)

    assert health.json()["xiaohongshu"] == {"cookie": "guest"}
    assert "guest-a1" not in health.text


def test_guest_cookie_survives_a_restart(start, fake_fetcher, settings):
    fake_fetcher.add_page(IMAGE_URL, sample("login.html"), final_url=IMAGE_URL)
    fake_fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        first = resolve(client, IMAGE_URL)
        assert first.status_code == 200, first.text
        assert read_cookie_file(settings).startswith("# source=guest\n")

    with start() as client:
        health = client.get("/v1/health", headers=AUTH).json()
        assert health["xiaohongshu"] == {"cookie": "guest"}
        second = resolve(client, IMAGE_URL)

    assert second.status_code == 200, second.text
    assert fake_fetcher.page_calls[-1]["cookie"] == GUEST_COOKIE
    assert [call["url"] for call in fake_fetcher.page_calls].count(
        XHS_HOMEPAGE
    ) == 1


def test_guest_acquisition_cannot_overwrite_a_concurrent_upload(start, settings):
    fetcher = FakeFetcher()
    fetcher.add_page(IMAGE_URL, sample("login.html"), final_url=IMAGE_URL)
    fetcher.add_next_page(
        IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL
    )
    fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )
    original_fetch = fetcher.fetch

    async def fetch(url: str, *, cookie: str | None = None):
        if url == XHS_HOMEPAGE:
            # Simulate an upload landing while the guest cookie is in flight.
            seed_cookie(settings, UPLOADED_COOKIE)
        return await original_fetch(url, cookie=cookie)

    fetcher.fetch = fetch  # type: ignore[method-assign]

    with start(fetcher=fetcher) as client:
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert [call["cookie"] for call in fetcher.page_calls] == [
        None,
        None,
        UPLOADED_COOKIE,
    ]
    text = read_cookie_file(settings)
    assert text.startswith("# source=uploaded\n")
    assert text.endswith(UPLOADED_COOKIE + "\n")


def _collect(client, url: str):
    response = client.post(
        "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": url}
    )
    assert response.status_code == 201, response.text
    return wait_terminal(client, response.json()["id"])


def test_collect_uses_the_uploaded_cookie(start, fake_fetcher, settings):
    fake_fetcher.add_page(VIDEO_URL, sample("video_origin.html"), final_url=VIDEO_URL)

    with start() as client:
        upload = client.put(
            "/v1/xiaohongshu/cookies",
            headers=AUTH,
            json={"cookie": UPLOADED_COOKIE},
        )
        assert upload.status_code == 204, upload.text
        job = _collect(client, VIDEO_URL)

    assert job["status"] == "succeeded", job
    assert fake_fetcher.page_calls[0]["cookie"] == UPLOADED_COOKIE


def test_blocked_collect_acquires_a_guest_cookie(
    start, fake_fetcher, settings
):
    fake_fetcher.add_page(VIDEO_URL, sample("login.html"), final_url=VIDEO_URL)
    fake_fetcher.add_next_page(
        VIDEO_URL, sample("video_origin.html"), final_url=VIDEO_URL
    )
    fake_fetcher.add_page(
        XHS_HOMEPAGE,
        "<html></html>",
        set_cookie={"a1": "guest-a1", "web_session": "guest-session"},
    )

    with start() as client:
        job = _collect(client, VIDEO_URL)

    assert job["status"] == "succeeded", job
    assert [call["cookie"] for call in fake_fetcher.page_calls] == [
        None,
        None,
        GUEST_COOKIE,
    ]
    assert read_cookie_file(settings).startswith("# source=guest\n")


def test_uploaded_cookie_survives_a_restart(start, fake_fetcher, settings):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)

    with start() as client:
        upload = client.put(
            "/v1/xiaohongshu/cookies",
            headers=AUTH,
            json={"cookie": UPLOADED_COOKIE},
        )
        assert upload.status_code == 204, upload.text

    with start() as client:
        health = client.get("/v1/health", headers=AUTH).json()
        assert health["xiaohongshu"] == {"cookie": "uploaded"}
        response = resolve(client, IMAGE_URL)

    assert response.status_code == 200, response.text
    assert fake_fetcher.page_calls[0]["cookie"] == UPLOADED_COOKIE

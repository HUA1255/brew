"""Transport-level page failures get exactly one retry on a fresh session.

``FetchNetworkError`` means the connection itself failed (DNS, TLS, reset),
so the resolve pipeline discards the curl_cffi session and tries the page once
more. Timeouts, HTTP 4xx/5xx and login walls are not transport failures and
must not be retried.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

import pytest
from curl_cffi.const import CurlECode
from curl_cffi.requests.exceptions import (
    ConnectionError as CurlConnectionError,
    DNSError,
    RequestException,
    SSLError,
)

from brew.xhs.fetcher import FetchCause, fetch_cause, network_reason
from helpers import AUTH

SAMPLES = Path(__file__).parent / "samples" / "xhs"
IMAGE_URL = (
    "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
SECRET_COOKIE = "a1=COOKIE_SECRET_A1; web_session=COOKIE_SECRET_SESSION"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def seed_cookie(settings, cookie: str) -> None:
    settings.cookie_file.parent.mkdir(parents=True, exist_ok=True)
    settings.cookie_file.write_text(
        f"# source=uploaded\n# updated_at=2026-11-01T00:00:00+00:00\n{cookie}\n",
        encoding="utf-8",
        newline="\n",
    )


def resolve(client, url: str = IMAGE_URL):
    return client.post("/v1/resolve", headers=AUTH, json={"url": url})


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"detail", "error_code", "stage"}
    assert body["error_code"] == code
    assert body["stage"] == "resolve"
    return body


def test_network_failure_is_retried_once_on_a_fresh_session(start, fake_fetcher):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.page_modes = ["network"]

    with start() as client:
        response = resolve(client)

    assert response.status_code == 200, response.text
    assert response.json()["title"] == "周末散步"
    assert len(fake_fetcher.page_calls) == 2
    assert fake_fetcher.resets == 1


def test_two_network_failures_return_502_after_two_attempts(start, fake_fetcher):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "network"

    with start() as client:
        response = resolve(client)

    assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    assert len(fake_fetcher.page_calls) == 2
    assert fake_fetcher.resets == 1


def test_timeout_is_not_retried(start, fake_fetcher):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "timeout"

    with start() as client:
        response = resolve(client)

    assert_error(response, 504, "DOWNLOAD_TIMEOUT")
    assert len(fake_fetcher.page_calls) == 1
    assert fake_fetcher.resets == 0


@pytest.mark.parametrize("status_code", [404, 500])
def test_http_status_errors_are_not_retried(start, fake_fetcher, status_code):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.status_code = status_code

    with start() as client:
        response = resolve(client)

    assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    assert len(fake_fetcher.page_calls) == 1
    assert fake_fetcher.resets == 0


def test_retry_still_respects_the_page_rate_limiter(
    start, settings, fake_fetcher
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "network"
    rate_settings = replace(settings, xhs_min_interval=0.25)

    with start(app_settings=rate_settings) as client:
        response = resolve(client)

    assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    times = [call["time"] for call in fake_fetcher.page_calls]
    assert len(times) == 2
    assert times[1] - times[0] >= 0.24


def test_network_failure_warns_without_query_string_or_cookie(
    start, settings, fake_fetcher, caplog
):
    seed_cookie(settings, SECRET_COOKIE)
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "network"
    fake_fetcher.failure_cause = FetchCause(
        "ConnectionError", 56, "curl: (56) Recv failure: Connection was reset"
    )

    with caplog.at_level(logging.WARNING, logger="brew.xhs.client"):
        with start() as client:
            response = resolve(client)

    assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    assert fake_fetcher.page_calls[0]["cookie"] == SECRET_COOKIE
    warnings = [r for r in caplog.records if r.name == "brew.xhs.client"]
    assert len(warnings) == 2
    text = caplog.text
    assert "stage=resolve" in text
    assert "exception=FetchNetworkError" in text
    assert "curl_code=56" in text
    assert "Recv failure: Connection was reset" in text
    assert "elapsed_ms=" in text
    assert "www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b" in text
    assert "xsec_token" not in text
    assert "TOKEN_IMAGE" not in text
    assert "COOKIE_SECRET" not in text


def test_timeout_warns_with_the_curl_cause(start, fake_fetcher, caplog):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "timeout"
    fake_fetcher.failure_cause = FetchCause(
        "Timeout", 28, "curl: (28) Operation timed out after 5000 milliseconds"
    )

    with caplog.at_level(logging.WARNING, logger="brew.xhs.client"):
        with start() as client:
            response = resolve(client)

    assert_error(response, 504, "DOWNLOAD_TIMEOUT")
    warnings = [r for r in caplog.records if r.name == "brew.xhs.client"]
    assert len(warnings) == 1
    text = caplog.text
    assert "stage=resolve" in text
    assert "exception=FetchTimeout" in text
    assert "curl_code=28" in text
    assert "Operation timed out" in text
    assert "elapsed_ms=" in text


def test_network_error_detail_names_the_reason_without_leaking_details(
    start, fake_fetcher
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    fake_fetcher.mode = "network"
    fake_fetcher.network_reason = "连接被重置"
    fake_fetcher.failure_cause = FetchCause(
        "ConnectionError", 56, "curl: (56) Recv failure: Connection was reset"
    )

    with start() as client:
        response = resolve(client)

    body = assert_error(response, 502, "DOWNLOAD_NETWORK_ERROR")
    assert body["detail"] == "小红书页面请求失败（连接被重置）"
    assert "curl" not in body["detail"]
    assert "Recv failure" not in body["detail"]
    assert "xsec_token" not in body["detail"]
    assert "TOKEN_IMAGE" not in body["detail"]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (
            DNSError(
                "curl: (6) Could not resolve host: www.xiaohongshu.com",
                CurlECode.COULDNT_RESOLVE_HOST,
            ),
            "DNS 解析失败",
        ),
        (
            SSLError(
                "curl: (35) OpenSSL SSL_connect: Connection reset by peer",
                CurlECode.SSL_CONNECT_ERROR,
            ),
            "TLS 握手失败",
        ),
        (
            SSLError(
                "curl: (60) SSL certificate problem",
                CurlECode.PEER_FAILED_VERIFICATION,
            ),
            "TLS 握手失败",
        ),
        (
            CurlConnectionError(
                "curl: (56) Recv failure: Connection was reset",
                CurlECode.RECV_ERROR,
            ),
            "连接被重置",
        ),
        (
            CurlConnectionError(
                "curl: (7) Failed to connect to www.xiaohongshu.com port 443",
                CurlECode.COULDNT_CONNECT,
            ),
            "连接被重置",
        ),
        (RequestException("curl: (0) something else", 0), "其他网络错误"),
    ],
)
def test_curl_failures_get_a_coarse_reason(error, reason):
    assert network_reason(error) == reason


def test_fetch_cause_keeps_the_curl_class_code_and_message():
    message = "curl: (56) Recv failure: Connection was reset"
    error = CurlConnectionError(message, CurlECode.RECV_ERROR)

    assert fetch_cause(error) == FetchCause("ConnectionError", 56, message)

"""JSON responses declare UTF-8 so Windows PowerShell 5.1 decodes Chinese.

PowerShell 5.1 falls back to ISO-8859-1 when ``Content-Type`` carries no
charset, which mangles Chinese ``title``/``desc`` fields even though the body
is UTF-8. These are contract tests at the HTTP seam: the header must say
``charset=utf-8`` and the raw body must decode as UTF-8 for both success and
error responses.
"""

from __future__ import annotations

from pathlib import Path

from helpers import AUTH

SAMPLES = Path(__file__).parent / "samples" / "xhs"
IMAGE_URL = (
    "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
JSON_CONTENT_TYPE = "application/json; charset=utf-8"


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def test_success_response_declares_utf8_and_round_trips_chinese(
    start, fake_fetcher
):
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)

    with start() as client:
        response = client.post("/v1/resolve", headers=AUTH, json={"url": IMAGE_URL})

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == JSON_CONTENT_TYPE
    # Decode the raw body the way a charset-aware client does, not via .json().
    assert "周末散步" in response.content.decode("utf-8")
    assert response.json()["title"] == "周末散步"


def test_error_response_declares_utf8_and_round_trips_chinese(start):
    with start() as client:
        response = client.get("/v1/does-not-exist", headers=AUTH)

    assert response.status_code == 404, response.text
    assert response.headers["content-type"] == JSON_CONTENT_TYPE
    assert "接口不存在" in response.content.decode("utf-8")
    assert response.json()["detail"] == "接口不存在"


def test_auth_error_response_declares_utf8(start):
    with start() as client:
        response = client.get("/v1/jobs")

    assert response.status_code == 401, response.text
    assert response.headers["content-type"] == JSON_CONTENT_TYPE

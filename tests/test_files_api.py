"""HTTP tests for collected file listing, downloads, deletion and cascade."""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from helpers import AUTH, UNKNOWN_JOB_ID, wait_terminal

SAMPLES = Path(__file__).parent / "samples" / "xhs"

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
VIDEO_URL = (
    "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4c"
    "?xsec_token=TOKEN_ORIGIN&xsec_source=pc_share"
)
IMAGE_MEDIA = [
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/bbb222",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/ccc333",
]
PAYLOADS = {
    IMAGE_MEDIA[0]: (b"jpeg-bytes-001", "image/jpeg"),
    IMAGE_MEDIA[1]: (b"png-bytes-002", "image/png"),
    IMAGE_MEDIA[2]: (b"webp-bytes-003", "image/webp"),
}


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def seed(fake_fetcher) -> None:
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    for url, (payload, content_type) in PAYLOADS.items():
        fake_fetcher.add_bytes(url, payload, content_type=content_type)


def collect(client, url: str = IMAGE_URL) -> str:
    response = client.post("/v1/jobs", headers=AUTH, json={"kind": "collect", "url": url})
    assert response.status_code == 201, response.text
    job_id = response.json()["id"]
    assert wait_terminal(client, job_id)["status"] == "succeeded"
    return job_id


def file_items(client, job_id: str) -> list[dict]:
    response = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def assert_error(response, status: int, code: str) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["error_code"] == code
    assert body["stage"] == "file"
    assert body["detail"]
    return body


def test_each_file_downloads_its_original_bytes(start, fake_fetcher, settings):
    seed(fake_fetcher)

    with start() as client:
        job_id = collect(client)
        items = file_items(client, job_id)
        assert [item["filename"] for item in items] == ["01.jpg", "02.png", "03.webp"]

        for item in items:
            response = client.get(
                f"/v1/jobs/{job_id}/files/{item['id']}/content", headers=AUTH
            )
            assert response.status_code == 200, response.text
            expected, content_type = PAYLOADS[IMAGE_MEDIA[items.index(item)]]
            assert response.content == expected
            assert response.headers["content-type"] == content_type
            assert response.headers["content-disposition"] == (
                f'attachment; filename="{item["filename"]}"'
            )

    assert (settings.data_dir / "jobs" / job_id / "01.jpg").exists()


def test_delete_file_removes_blob_and_row(start, fake_fetcher, settings):
    seed(fake_fetcher)

    with start() as client:
        job_id = collect(client)
        items = file_items(client, job_id)
        target = items[1]
        path = settings.data_dir / "jobs" / job_id / target["filename"]
        assert path.exists()

        response = client.delete(
            f"/v1/jobs/{job_id}/files/{target['id']}", headers=AUTH
        )

        assert response.status_code == 204
        assert response.content == b""
        assert not path.exists()
        remaining = file_items(client, job_id)
        assert [item["id"] for item in remaining] == [items[0]["id"], items[2]["id"]]

        missing = client.get(
            f"/v1/jobs/{job_id}/files/{target['id']}/content", headers=AUTH
        )
        assert_error(missing, 404, "FILE_NOT_FOUND")

        again = client.delete(
            f"/v1/jobs/{job_id}/files/{target['id']}", headers=AUTH
        )
        assert_error(again, 404, "FILE_NOT_FOUND")


def test_delete_file_that_belongs_to_another_job_is_not_found(
    start, fake_fetcher
):
    seed(fake_fetcher)
    fake_fetcher.add_page(VIDEO_URL, sample("video_origin.html"), final_url=VIDEO_URL)

    with start() as client:
        first_job = collect(client)
        second_job = collect(client, VIDEO_URL)
        target = file_items(client, first_job)[0]

        response = client.delete(
            f"/v1/jobs/{second_job}/files/{target['id']}", headers=AUTH
        )

    assert_error(response, 404, "FILE_NOT_FOUND")


def test_unknown_file_ids_are_404(start, fake_fetcher):
    seed(fake_fetcher)

    with start() as client:
        job_id = collect(client)
        missing_id = str(uuid.uuid4())

        content = client.get(
            f"/v1/jobs/{job_id}/files/{missing_id}/content", headers=AUTH
        )
        assert_error(content, 404, "FILE_NOT_FOUND")

        deletion = client.delete(
            f"/v1/jobs/{job_id}/files/{missing_id}", headers=AUTH
        )
        assert_error(deletion, 404, "FILE_NOT_FOUND")


@pytest.mark.parametrize("verb", ["list", "content", "delete"])
def test_file_endpoints_on_unknown_job_are_job_not_found(start, verb):
    with start() as client:
        if verb == "list":
            response = client.get(f"/v1/jobs/{UNKNOWN_JOB_ID}/files", headers=AUTH)
        elif verb == "content":
            response = client.get(
                f"/v1/jobs/{UNKNOWN_JOB_ID}/files/{uuid.uuid4()}/content",
                headers=AUTH,
            )
        else:
            response = client.delete(
                f"/v1/jobs/{UNKNOWN_JOB_ID}/files/{uuid.uuid4()}", headers=AUTH
            )

    assert response.status_code == 404, response.text
    body = response.json()
    assert body["error_code"] == "JOB_NOT_FOUND"
    assert body["stage"] == "file"


def test_delete_job_cascades_files_and_blobs(start, fake_fetcher, settings):
    seed(fake_fetcher)

    with start() as client:
        job_id = collect(client)
        items = file_items(client, job_id)
        staging = settings.data_dir / "jobs" / job_id
        assert staging.exists()

        response = client.delete(f"/v1/jobs/{job_id}", headers=AUTH)

        assert response.status_code == 204
        assert not staging.exists()
        assert client.get(f"/v1/jobs/{job_id}", headers=AUTH).status_code == 404
        assert (
            client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).status_code == 404
        )
        assert (
            client.get(
                f"/v1/jobs/{job_id}/files/{items[0]['id']}/content", headers=AUTH
            ).status_code
            == 404
        )


def test_business_collect_and_download_without_deletion(start, settings, fake_fetcher):
    seed(fake_fetcher)
    headers = {"Authorization": "Bearer example-business"}
    settings = replace(settings, business_token="example-business")
    with start(app_settings=settings) as client:
        response = client.post(
            "/v1/jobs", headers=headers, json={"kind": "collect", "url": IMAGE_URL}
        )
        assert response.status_code == 201
        job_id = response.json()["id"]
        assert wait_terminal(client, job_id, headers=headers)["status"] == "succeeded"
        path = f"/v1/jobs/{job_id}"
        result = client.get(f"{path}/result", headers=headers).json()["result"]
        files = client.get(f"{path}/files", headers=headers).json()["items"]
        assert files == result["files"]
        item = files[0]
        target = f"{path}/files/{item['id']}"
        assert client.delete(target, headers=headers).status_code == 403
        assert client.delete(path, headers=headers).status_code == 403
        original = client.get(item["download_url"], headers=headers)
        assert original.content == b"jpeg-bytes-001"
        assert client.delete(target, headers=AUTH).status_code == 204
        assert client.delete(path, headers=AUTH).status_code == 204

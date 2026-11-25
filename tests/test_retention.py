"""Retention: unpicked collect files expire after ``retention_days``."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from brew.store import FileStore, JobStore
from helpers import AUTH, wait_terminal

SAMPLES = Path(__file__).parent / "samples" / "xhs"

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

IMAGE_ID = "68a1b2c3d4e5f60718293a4b"
IMAGE_URL = (
    f"https://www.xiaohongshu.com/explore/{IMAGE_ID}"
    "?xsec_token=TOKEN_IMAGE&xsec_source=pc_share"
)
IMAGE_MEDIA = [
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/aaa111",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/bbb222",
    "https://sns-img-bd.xhscdn.com/notes/2026/11/25/ccc333",
]


def sample(name: str) -> str:
    return (SAMPLES / name).read_text(encoding="utf-8")


def seed(fake_fetcher) -> None:
    fake_fetcher.add_page(IMAGE_URL, sample("image_note.html"), final_url=IMAGE_URL)
    for index, url in enumerate(IMAGE_MEDIA):
        fake_fetcher.add_bytes(
            url, f"payload-{index}".encode(), content_type="image/jpeg"
        )


def collect_at(client, settings) -> tuple[str, list[dict], Path]:
    response = client.post(
        "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": IMAGE_URL}
    )
    assert response.status_code == 201, response.text
    job_id = response.json()["id"]
    assert wait_terminal(client, job_id)["status"] == "succeeded"
    items = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json()["items"]
    assert len(items) == 3
    for item in items:
        content = client.get(item["download_url"], headers=AUTH)
        assert content.status_code == 200, content.text
    return job_id, items, settings.data_dir / "jobs" / job_id


def test_unpicked_files_older_than_retention_are_cleaned_on_startup(
    start, fake_fetcher, settings
):
    seed(fake_fetcher)

    with start(clock=lambda: T0) as client:
        job_id, items, staging = collect_at(client, settings)
        assert sorted(path.name for path in staging.iterdir()) == [
            "01.jpg",
            "02.jpg",
            "03.jpg",
        ]
        target = items[0]["id"]

    with start(clock=lambda: T0 + timedelta(days=31)) as client:
        listed = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH)

        assert listed.status_code == 200
        assert listed.json() == {"items": [], "total": 0}

        content = client.get(
            f"/v1/jobs/{job_id}/files/{target}/content", headers=AUTH
        )
        assert content.status_code == 404
        assert content.json()["error_code"] == "FILE_NOT_FOUND"
        assert content.json()["stage"] == "file"

        # The job row itself is untouched.
        assert client.get(f"/v1/jobs/{job_id}", headers=AUTH).status_code == 200

    assert not staging.exists()


def test_files_within_retention_survive_restart(start, fake_fetcher, settings):
    seed(fake_fetcher)

    with start(clock=lambda: T0) as client:
        job_id, items, staging = collect_at(client, settings)

    with start(clock=lambda: T0 + timedelta(days=29)) as client:
        listed = client.get(f"/v1/jobs/{job_id}/files", headers=AUTH).json()
        assert listed["total"] == 3
        response = client.get(
            f"/v1/jobs/{job_id}/files/{items[0]['id']}/content", headers=AUTH
        )
        assert response.status_code == 200

    assert all((staging / item["filename"]).exists() for item in items)


def test_files_of_active_jobs_are_never_cleaned(settings, start):
    store = JobStore(settings.db_path)
    job = store.create("other", {})
    assert store.mark_running(job.id, "resolve", 0.2)
    store.close()

    staging = settings.data_dir / "jobs" / job.id
    staging.mkdir(parents=True)
    path = staging / "01.jpg"
    path.write_bytes(b"active-job-bytes")
    file_store = FileStore(settings.db_path)
    try:
        record = file_store.create(
            job_id=job.id,
            filename="01.jpg",
            content_type="image/jpeg",
            size_bytes=len(b"active-job-bytes"),
            sha256="unused",
            stored_path=str(path),
            created_at=T0.isoformat(),
        )
    finally:
        file_store.close()

    with start(clock=lambda: T0 + timedelta(days=31)) as client:
        listed = client.get(f"/v1/jobs/{job.id}/files", headers=AUTH)

        assert listed.status_code == 200, listed.text
        assert listed.json()["total"] == 1
        content = client.get(
            f"/v1/jobs/{job.id}/files/{record.id}/content", headers=AUTH
        )
        assert content.status_code == 200
        assert content.content == b"active-job-bytes"

    assert path.exists()

"""HTTP test helpers: auth headers, submission and polling."""

from __future__ import annotations

import time

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
UNKNOWN_JOB_ID = "00000000-0000-0000-0000-000000000000"

TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


def material(kind: str, content: str) -> dict:
    return {"kind": kind, "content": content}


def submit(
    client,
    materials: list[dict],
    *,
    job_type: str | None = None,
    background: dict | None = None,
    headers: dict | None = None,
):
    payload: dict = {"kind": "summary", "materials": materials}
    if job_type is not None:
        payload["type"] = job_type
    if background is not None:
        payload["background"] = background
    return client.post("/v1/jobs", headers=headers or AUTH, json=payload)


def wait_for(client, job_id: str, predicate, timeout: float = 5.0, *, headers=None) -> dict:
    deadline = time.monotonic() + timeout
    last: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/v1/jobs/{job_id}", headers=headers or AUTH)
        assert response.status_code == 200, response.text
        last = response.json()
        if predicate(last):
            return last
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never satisfied predicate; last={last}")


def wait_terminal(client, job_id: str, timeout: float = 5.0, *, headers=None) -> dict:
    return wait_for(
        client, job_id, lambda job: job["status"] in TERMINAL,
        timeout=timeout, headers=headers,
    )

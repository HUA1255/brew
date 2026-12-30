"""Exercise the real server, including Uvicorn's own request logging."""

import os
import re
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path


def test_rejected_query_is_absent_from_server_logs(tmp_path: Path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BREW_")}
    env.update(BREW_API_TOKEN="example-full", BREW_DATA_DIR=str(tmp_path / "data"))
    log = tmp_path / "logs" / "brew-server.log"
    command = [sys.executable, "-m", "brew.server", "--host", "127.0.0.1", "--port", "0"]
    with subprocess.Popen(
        command, env=env, cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    ) as server:
        try:
            deadline = time.monotonic() + 20
            while server.poll() is None and time.monotonic() < deadline:
                if log.exists():
                    bound = re.search(rb"Uvicorn running on http://127\.0\.0\.1:(\d+)", log.read_bytes())
                    if bound:
                        break
                time.sleep(0.05)
            else:
                raise AssertionError("Brew failed to bind its temporary port")

            conn = HTTPConnection("127.0.0.1", int(bound[1]), timeout=5)
            try:
                conn.request("GET", "/v1/health?business_token=example-query-marker")
                response = conn.getresponse()
                assert response.status == 401
                assert b"AUTH_QUERY_TOKEN_REJECTED" in response.read()
            finally:
                conn.close()
        finally:
            server.terminate()
            console, _ = server.communicate(timeout=10)

    for output in (console, log.read_bytes()):
        assert b"Uvicorn running" in output
        assert b"example-query-marker" not in output


def test_server_cannot_override_local_binding_or_trust_proxy_headers(monkeypatch, tmp_path):
    import pytest
    import uvicorn
    from brew.server import main

    for key in list(os.environ):
        if key.startswith("BREW_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BREW_API_TOKEN", "example")
    monkeypatch.setenv("BREW_ACCESS_MODE", "local")
    monkeypatch.setenv("BREW_HOST", "::1")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    monkeypatch.setattr("brew.server.setup_logging", lambda path: None)
    options = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: options.update(kw))
    with pytest.raises(RuntimeError, match="BREW_HOST"):
        main(["--host", "0.0.0.0"])
    main([])
    assert options["proxy_headers"] is False
    assert options["host"] == "::1"

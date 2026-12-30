"""Shared fixtures: test settings, fake model and a repeatable app starter."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from brew.app import create_app
from brew.config import Settings
from fakes import FakeFetcher, FakeModel
from helpers import TOKEN

_UNSET = object()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    secrets_dir = tmp_path / "secrets"
    return Settings(
        api_token=TOKEN,
        data_dir=data_dir,
        secrets_dir=secrets_dir,
        db_path=data_dir / "brew.db",
        cookie_file=secrets_dir / "xiaohongshu-cookies.txt",
        opencode_base="http://opencode-fake",
        opencode_api_key="go-key-1",
        summary_model="deepseek-v4.1-flash",
        vision_model="qwen-vl-max",
        http_timeout=5.0,
        retention_days=30,
        xhs_min_interval=0.0,
        retention_interval=3600.0,
        host="127.0.0.1",
        port=17498,
        commit=None,
        log_dir=tmp_path / "logs",
    )


@pytest.fixture
def fake_model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def fake_fetcher() -> FakeFetcher:
    return FakeFetcher()


@pytest.fixture
def start(settings: Settings, fake_model: FakeModel, fake_fetcher: FakeFetcher):
    @contextlib.contextmanager
    def _start(
        *,
        transport=_UNSET,
        fetcher=_UNSET,
        link_transport=None,
        search_transport=None,
        page_transport=None,
        raise_server_exceptions: bool = True,
        app_settings: Settings | None = None,
        client_address=("testclient", 50000),
        clock=None,
    ):
        resolved_settings = app_settings or settings
        resolved_transport = (
            fake_model.transport if transport is _UNSET else transport
        )
        resolved_fetcher = fake_fetcher if fetcher is _UNSET else fetcher
        app = create_app(
            resolved_settings,
            llm_transport=resolved_transport,
            fetcher=resolved_fetcher,
            link_transport=link_transport,
            search_transport=search_transport,
            page_transport=page_transport,
            clock=clock,
        )
        with TestClient(
            app, client=client_address, raise_server_exceptions=raise_server_exceptions
        ) as client:
            yield client

    return _start

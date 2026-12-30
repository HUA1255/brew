"""Settings: required env vars, defaults and the settings.env file."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from brew.config import Settings


def _clear_brew_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("BREW_"):
            monkeypatch.delenv(key, raising=False)


def test_missing_required_env_vars_raise(monkeypatch):
    _clear_brew_env(monkeypatch)
    with pytest.raises(RuntimeError) as excinfo:
        Settings.from_env()

    message = str(excinfo.value)
    assert message.startswith("缺少环境变量")
    for name in ("BREW_API_TOKEN", "BREW_DATA_DIR"):
        assert name in message


def test_from_env_applies_defaults_and_derived_paths(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    data_dir = tmp_path / "data"
    monkeypatch.setenv("BREW_API_TOKEN", "tok")
    monkeypatch.setenv("BREW_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BREW_OPENCODE_API_KEY", "key")

    settings = Settings.from_env()

    assert settings.api_token == "tok"
    assert settings.opencode_api_key == "key"
    assert settings.data_dir == data_dir
    assert settings.secrets_dir == tmp_path / "secrets"
    assert settings.db_path == data_dir / "brew.db"
    assert settings.cookie_file == tmp_path / "secrets" / "xiaohongshu-cookies.txt"
    assert settings.log_dir == tmp_path / "logs"
    assert settings.opencode_base == "https://opencode.ai"
    assert settings.summary_model == "deepseek-v4.1-flash"
    assert settings.vision_model == "qwen-vl-max"
    assert settings.http_timeout == 120.0
    assert settings.retention_days == 30
    assert settings.xhs_min_interval == 6.0
    assert settings.retention_interval == 3600.0
    assert settings.host == "0.0.0.0"
    assert settings.port == 17498
    assert settings.commit is None


def test_retention_interval_env_var_keeps_its_name(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_API_TOKEN", "tok")
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("BREW_OPENCODE_API_KEY", "key")
    monkeypatch.setenv("BREW_RETENTION_INTERVAL", "120")

    settings = Settings.from_env()

    assert settings.retention_interval == 120.0


def test_settings_file_fills_missing_keys_and_env_wins(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    data_dir = tmp_path / "data"
    settings_file = tmp_path / "settings.env"
    settings_file.write_text(
        "\n".join(
            [
                "# comment",
                'BREW_API_TOKEN="file-token"',
                f"BREW_DATA_DIR={data_dir.as_posix()}",
                "BREW_OPENCODE_API_KEY=file-key",
                "BREW_PORT=18001",
                "BREW_HTTP_TIMEOUT=42.5",
                "BREW_X_MEDIA_PROXY=http://proxy.example:8080",
                "",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("BREW_SETTINGS_FILE", str(settings_file))
    monkeypatch.setenv("BREW_API_TOKEN", "env-token")

    settings = Settings.from_env()

    assert settings.api_token == "env-token"
    assert settings.opencode_api_key == "file-key"
    assert settings.data_dir == data_dir
    assert settings.port == 18001
    assert settings.http_timeout == 42.5
    assert settings.x_media_proxy == "http://proxy.example:8080"
    assert settings.x_media_proxy not in repr(settings)


def test_root_secrets_settings_file_is_the_fallback(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    data_dir = tmp_path / "data"
    (secrets / "settings.env").write_text(
        f"BREW_API_TOKEN=from-root\nBREW_DATA_DIR={data_dir.as_posix()}\n"
        "BREW_OPENCODE_API_KEY=root-key\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("BREW_ROOT", str(tmp_path))

    settings = Settings.from_env()

    assert settings.api_token == "from-root"
    assert settings.opencode_api_key == "root-key"
    assert settings.data_dir == data_dir


def test_for_openapi_does_not_read_the_environment(monkeypatch):
    _clear_brew_env(monkeypatch)
    settings = Settings.for_openapi()
    assert settings.api_token
    assert settings.opencode_api_key
    assert settings.data_dir == Path("data")
    assert settings.port == 17498


def test_settings_can_be_built_from_the_contract_fields_alone(tmp_path):
    settings = Settings(
        api_token="tok",
        data_dir=tmp_path / "data",
        secrets_dir=tmp_path / "secrets",
        db_path=tmp_path / "data" / "brew.db",
        cookie_file=tmp_path / "secrets" / "cookies.txt",
        opencode_base="https://opencode.ai",
        opencode_api_key="key",
        summary_model="deepseek-v4.1-flash",
        vision_model="qwen-vl-max",
        http_timeout=120.0,
        retention_days=30,
        xhs_min_interval=6.0,
        retention_interval=3600.0,
        host="0.0.0.0",
        port=17498,
        commit=None,
    )
    assert settings.log_dir is None


def test_collect_only_needs_token_and_storage(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_API_TOKEN", "test")
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path))
    assert Settings.from_env().opencode_api_key == ""


@pytest.mark.parametrize("disabled", ["summary", "vision"])
def test_blank_model_disables_only_that_model(monkeypatch, tmp_path, disabled):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_API_TOKEN", "test")
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BREW_OPENCODE_API_KEY", "example")
    monkeypatch.setenv(f"BREW_{disabled.upper()}_MODEL", "")
    config = Settings.from_env()
    assert config.summary_configured == (disabled != "summary")
    assert config.vision_configured == (disabled != "vision")


def test_business_token_is_optional_and_redacted(monkeypatch, tmp_path):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_API_TOKEN", "example-full")
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path))
    assert Settings.from_env().business_token is None
    monkeypatch.setenv("BREW_BUSINESS_TOKEN", "example-business")
    settings = Settings.from_env()
    assert settings.business_token == "example-business"
    assert "example-business" not in repr(settings)
    assert "example-full" not in repr(settings)


@pytest.mark.parametrize("value", ["", " ", "example-full", " example-full "])
def test_reject_ambiguous_business_token(monkeypatch, tmp_path, value):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_API_TOKEN", "example-full")
    monkeypatch.setenv("BREW_BUSINESS_TOKEN", value)
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="BREW_BUSINESS_TOKEN") as error:
        Settings.from_env()
    assert "example-full" not in str(error.value)


@pytest.mark.parametrize("mode,host,peer", [
    ("", "127.0.0.1", None),
    ("auto", "127.0.0.1", None),
    ("local", "0.0.0.0", None),
    ("local", "::", None),
    *[("trusted_network", "0.0.0.0", ip) for ip in (
        None, "", "example.org", "*", "192.0.2.0/24", "::", "0.0.0.0",
        "ff02::1", "255.255.255.255", "::ffff:0.0.0.0", "2001:db8::1%3",
    )],
])
def test_invalid_access_policy_stops_startup(monkeypatch, tmp_path, mode, host, peer):
    _clear_brew_env(monkeypatch)
    monkeypatch.setenv("BREW_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BREW_API_TOKEN", "example")
    monkeypatch.setenv("BREW_HOST", host)
    monkeypatch.setenv("BREW_ACCESS_MODE", mode)
    if peer is not None:
        monkeypatch.setenv("BREW_TRUSTED_IP", peer)
    with pytest.raises(RuntimeError, match="BREW_"):
        Settings.from_env()


@pytest.mark.parametrize("mode", ["token", "trusted_network"])
def test_service_access_settings_survive_inherited_environment(monkeypatch, tmp_path, mode):
    _clear_brew_env(monkeypatch)
    file = tmp_path / "settings.example"
    file.write_text(
        "BREW_API_TOKEN=example\nBREW_DATA_DIR=data\n"
        f"BREW_ACCESS_MODE={mode}\nBREW_TRUSTED_IP=192.0.2.3\n"
    )
    monkeypatch.setenv("BREW_SETTINGS_FILE", str(file))
    monkeypatch.setenv("BREW_ACCESS_MODE", "trusted_network")
    monkeypatch.setenv("BREW_TRUSTED_IP", "192.0.2.4")
    assert Settings.from_env().allows_source(("192.0.2.4", 80))

    monkeypatch.setenv("BREW_MANAGED_SERVICE", "1")
    policy = Settings.from_env()
    assert policy.access_mode == mode
    assert not policy.allows_source(("192.0.2.4", 80))
    assert policy.allows_source(("192.0.2.3", 80)) == (mode == "trusted_network")

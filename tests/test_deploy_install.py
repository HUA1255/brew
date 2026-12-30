"""Deployment seam: ``deploy/install.ps1 -DryRun`` must be safe an offline.

The Windows installer is the public interface for ticket #7. These tests run
the real script through Windows PowerShell (``powershell.exe``) and assert the
observable contract: exit code, printed plan, and that a dry run touches
nothing on disk. They never require admin rights, network access or a service.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = REPO_ROOT / "deploy" / "install.ps1"
SERVICE_TEMPLATE = REPO_ROOT / "deploy" / "BrewService.xml.template"

requires_windows = pytest.mark.skipif(
    sys.platform != "win32",
    reason="deploy/install.ps1 is exercised with Windows PowerShell",
)

POWERSHELL = shutil.which("powershell.exe") or shutil.which("powershell")

SETTINGS_KEYS = (
    "BREW_ROOT",
    "BREW_DATA_DIR",
    "BREW_SECRETS_DIR",
    "BREW_LOG_DIR",
    "BREW_API_TOKEN",
    "BREW_OPENCODE_BASE",
    "BREW_OPENCODE_API_KEY",
    "BREW_SUMMARY_MODEL",
    "BREW_VISION_MODEL",
    "BREW_RETENTION_DAYS",
    "BREW_XHS_MIN_INTERVAL",
    "BREW_HOST",
    "BREW_PORT",
    "BREW_GIT_COMMIT",
)


def _require_powershell() -> str:
    if not POWERSHELL:
        pytest.skip("Windows PowerShell is not available")
    return POWERSHELL


def _clean_environment(base: dict[str, str] | None = None) -> dict[str, str]:
    """Drop BREW_* variables so the dry-run plan is deterministic."""
    source = dict(os.environ if base is None else base)
    for key in list(source):
        if key.startswith("BREW_"):
            del source[key]
    return source


def _run_dry_run(*arguments: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    powershell = _require_powershell()
    command = [
        powershell,
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(INSTALL_SCRIPT),
        "-DryRun",
        *arguments,
    ]
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        env=_clean_environment(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def _combined_output(result: subprocess.CompletedProcess) -> str:
    return result.stdout + result.stderr


@requires_windows
def test_dry_run_prints_plan_and_creates_nothing(tmp_path: Path) -> None:
    root = tmp_path / "BrewRoot"

    result = _run_dry_run("-Root", str(root))

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "DRY RUN" in output
    assert "BREW_ACCESS_MODE=token" in output
    assert "Service:   Brew" in output
    assert "Port:      17498" in output
    assert "Port check:" in output
    assert "Bind:      0.0.0.0" in output
    assert str(root) in output
    assert str(root / "app") in output
    assert str(root / "venv") in output
    assert str(root / "data") in output
    assert str(root / "secrets") in output
    assert str(root / "logs") in output
    assert "http://127.0.0.1:17498/v1/health" in output
    for key in SETTINGS_KEYS:
        assert key in output, f"dry run did not mention {key}"
    assert "BREW_OPENCODE_API_KEY (optional, collection only)" in output
    assert "BREW_API_TOKEN (generated at install" in output
    assert "BREW_SETTINGS_FILE" in output
    assert "Inject every settings key" not in output
    assert "nothing was changed" in output
    assert not root.exists()


@requires_windows
def test_dry_run_honors_overrides(tmp_path: Path) -> None:
    root = tmp_path / "BrewDev"
    settings_file = tmp_path / "prepared" / "settings.env"

    result = _run_dry_run(
        "-Root",
        str(root),
        "-Port",
        "18000",
        "-BindAddress",
        "127.0.0.1",
        "-ServiceName",
        "BrewDev",
        "-Tag",
        "v0.1.0",
        "-SettingsPath",
        str(settings_file),
        "-HealthTimeoutSeconds",
        "7",
    )

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "Service:   BrewDev" in output
    assert "Port:      18000" in output
    assert "Bind:      127.0.0.1" in output
    assert "Tag:       v0.1.0" in output
    assert str(settings_file) in output
    assert "http://127.0.0.1:18000/v1/health" in output
    assert "7s" in output
    assert not root.exists()
    assert not settings_file.exists()


@requires_windows
def test_dry_run_warns_when_port_is_already_listening(tmp_path: Path) -> None:
    """An occupied -Port is a warning in a dry run, never a failure."""
    root = tmp_path / "BrewRoot"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]

        result = _run_dry_run("-Root", str(root), "-Port", str(port))

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert f"Port:      {port}" in output
    assert f"Port check: {port} is already listening" in output
    assert not root.exists()


@requires_windows
def test_dry_run_writes_default_model_settings(tmp_path: Path) -> None:
    """A fresh install records the built-in models, retention and throttle."""
    root = tmp_path / "BrewRoot"

    result = _run_dry_run("-Root", str(root))

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "BREW_OPENCODE_BASE=https://opencode.ai" in output
    assert "BREW_SUMMARY_MODEL=deepseek-v4.1-flash" in output
    assert "BREW_VISION_MODEL=qwen-vl-max" in output
    assert "BREW_RETENTION_DAYS=30" in output
    assert "BREW_XHS_MIN_INTERVAL=6.0" in output
    assert not root.exists()


@requires_windows
def test_dry_run_accepts_model_overrides(tmp_path: Path) -> None:
    """Command-line parameters become the planned settings values (#14)."""
    root = tmp_path / "BrewRoot"

    result = _run_dry_run(
        "-Root",
        str(root),
        "-SummaryModel",
        "summary-x",
        "-VisionModel",
        "vision-y",
        "-OpencodeBase",
        "https://gateway.example",
        "-RetentionDays",
        "7",
        "-XhsMinInterval",
        "2.5",
    )

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "BREW_OPENCODE_BASE=https://gateway.example" in output
    assert "BREW_SUMMARY_MODEL=summary-x" in output
    assert "BREW_VISION_MODEL=vision-y" in output
    assert "BREW_RETENTION_DAYS=7" in output
    assert "BREW_XHS_MIN_INTERVAL=2.5" in output
    assert not root.exists()


@requires_windows
def test_dry_run_preserves_existing_model_settings(tmp_path: Path) -> None:
    """An upgrade without model parameters keeps the settings file values."""
    root = tmp_path / "BrewRoot"
    settings_file = tmp_path / "existing-settings.env"
    settings_file.write_text(
        "BREW_SUMMARY_MODEL=file-summary\n"
        "BREW_VISION_MODEL=file-vision\n"
        "BREW_OPENCODE_BASE=https://file.example\n"
        "BREW_RETENTION_DAYS=9\n"
        "BREW_XHS_MIN_INTERVAL=1.5\n",
        encoding="utf-8",
    )

    result = _run_dry_run(
        "-Root", str(root), "-SettingsPath", str(settings_file)
    )

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "BREW_OPENCODE_BASE=https://file.example" in output
    assert "BREW_SUMMARY_MODEL=file-summary" in output
    assert "BREW_VISION_MODEL=file-vision" in output
    assert "BREW_RETENTION_DAYS=9" in output
    assert "BREW_XHS_MIN_INTERVAL=1.5" in output
    assert not root.exists()


@requires_windows
def test_dry_run_cli_model_overrides_settings_file(tmp_path: Path) -> None:
    """Explicit parameters win over values already in settings.env (#14)."""
    root = tmp_path / "BrewRoot"
    settings_file = tmp_path / "existing-settings.env"
    settings_file.write_text(
        "BREW_SUMMARY_MODEL=file-summary\n"
        "BREW_VISION_MODEL=file-vision\n",
        encoding="utf-8",
    )

    result = _run_dry_run(
        "-Root",
        str(root),
        "-SettingsPath",
        str(settings_file),
        "-SummaryModel",
        "cli-summary",
        "-VisionModel",
        "cli-vision",
    )

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "BREW_SUMMARY_MODEL=cli-summary" in output
    assert "BREW_VISION_MODEL=cli-vision" in output
    assert "BREW_SUMMARY_MODEL=file-summary" not in output
    assert "BREW_VISION_MODEL=file-vision" not in output
    assert not root.exists()


@requires_windows
def test_dry_run_rejects_invalid_retention_and_interval(tmp_path: Path) -> None:
    root = tmp_path / "BrewRoot"

    result = _run_dry_run("-Root", str(root), "-RetentionDays", "0")
    output = _combined_output(result)
    assert result.returncode != 0, output
    assert "-RetentionDays must be 1 or more" in output

    result = _run_dry_run("-Root", str(root), "-XhsMinInterval", "-1")
    output = _combined_output(result)
    assert result.returncode != 0, output
    assert "-XhsMinInterval must be a number of seconds, zero or more" in output
    assert not root.exists()


@requires_windows
def test_dry_run_never_prints_existing_secrets(tmp_path: Path) -> None:
    root = tmp_path / "BrewRoot"
    settings_file = tmp_path / "existing-settings.env"
    token_value = "dry-run-token-do-not-print"
    api_key_value = "dry-run-key-do-not-print"
    settings_file.write_text(
        "BREW_API_TOKEN=" + token_value + "\n"
        "BREW_BUSINESS_TOKEN=example-sensitive-business\n"
        "BREW_X_MEDIA_PROXY=https://example-sensitive-proxy.example\n"
        "BREW_OPENCODE_BASE=https://gateway.example/?key=example-sensitive-query\n"
        "CUSTOM_SETTING=example-sensitive-custom\n"
        "BREW_SEARCH_PROVIDER=tavily\nBREW_SEARCH_API_KEY=dry-run-search-secret\n"
        "BREW_OPENCODE_API_KEY=" + api_key_value + "\n",
        encoding="utf-8",
    )

    result = _run_dry_run(
        "-Root", str(root), "-SettingsPath", str(settings_file)
    )

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "example-sensitive-" not in output
    assert "BREW_BUSINESS_TOKEN (preserved" in output
    assert token_value not in output
    assert api_key_value not in output
    assert "dry-run-search-secret" not in output
    assert "BREW_SEARCH_PROVIDER=tavily" in output
    assert "BREW_SEARCH_API_KEY (preserved" in output
    assert "BREW_API_TOKEN (preserved" in output
    assert "BREW_OPENCODE_API_KEY (preserved" in output
    assert not root.exists()
    assert settings_file.read_text(encoding="utf-8").startswith("BREW_API_TOKEN=")


@requires_windows
def test_dry_run_warns_but_passes_without_uv_and_git(tmp_path: Path) -> None:
    root = tmp_path / "BrewRoot"
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    env = dict(os.environ)
    env["PATH"] = str(empty_path)
    env.pop("UV_PROJECT_ENVIRONMENT", None)

    result = _run_dry_run("-Root", str(root), env=env)

    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "uv was not found" in output
    assert "git was not found" in output
    assert not root.exists()


def test_service_template_is_valid_xml_with_expected_placeholders() -> None:
    assert SERVICE_TEMPLATE.is_file()
    text = SERVICE_TEMPLATE.read_text(encoding="utf-8")
    # Well-formed XML even before placeholders are substituted.
    import xml.etree.ElementTree as ElementTree

    ElementTree.fromstring(text)
    for placeholder in (
        "{{SERVICE_ID}}",
        "{{SERVICE_NAME}}",
        "{{SERVICE_DESCRIPTION}}",
        "{{PYTHON_EXE}}",
        "{{SERVER_ARGUMENTS}}",
        "{{WORKING_DIRECTORY}}",
        "{{LOG_DIRECTORY}}",
        "{{SERVICE_ENV}}",
    ):
        assert placeholder in text, f"template is missing {placeholder}"
    assert "roll-by-size" in text
    assert 'action="restart"' in text
    # Secrets live only in settings.env; the XML carries its path.
    assert "contains the Bearer token" not in text


@requires_windows
def test_rendered_service_xml_has_settings_path_and_no_secrets(tmp_path: Path) -> None:
    import xml.etree.ElementTree as ElementTree

    powershell = _require_powershell()
    renderer = REPO_ROOT / "deploy" / "render-service-xml.ps1"
    assert renderer.is_file(), "the XML renderer must be loadable without install.ps1"
    destination = tmp_path / "BrewService.xml"
    settings_path = r"C:\Brew\secrets\settings.env"

    def ps_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    command = (
        "$ErrorActionPreference = 'Stop'; "
        ". " + ps_quote(str(renderer)) + "; "
        "Write-ServiceXml "
        + "-TemplatePath " + ps_quote(str(SERVICE_TEMPLATE))
        + " -Destination " + ps_quote(str(destination))
        + " -SettingsPath " + ps_quote(settings_path)
        + " -PythonPath " + ps_quote(r"C:\Brew\venv\Scripts\python.exe")
        + " -Arguments " + ps_quote("-m brew.server --host 0.0.0.0 --port 17498")
        + " -WorkingDirectory " + ps_quote(r"C:\Brew\app")
        + " -LogDirectory " + ps_quote(r"C:\Brew\logs")
        + " -ServiceId " + ps_quote("Brew")
        + " -DisplayName " + ps_quote("Brew")
    )
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr

    text = destination.read_text(encoding="utf-8")
    root = ElementTree.fromstring(text)
    env = {element.get("name"): element.get("value") for element in root.findall("env")}
    assert env["BREW_SETTINGS_FILE"] == settings_path
    assert env["BREW_MANAGED_SERVICE"] == "1"
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert "BREW_API_TOKEN" not in env
    assert "BREW_OPENCODE_API_KEY" not in env
    assert '<env name="BREW_API_TOKEN"' not in text
    assert '<env name="BREW_OPENCODE_API_KEY"' not in text


@requires_windows
def test_install_script_parses_in_windows_powershell() -> None:
    powershell = _require_powershell()
    quoted = str(INSTALL_SCRIPT).replace("'", "''")
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "$null = [scriptblock]::Create((Get-Content -Raw -LiteralPath '"
        + quoted
        + "')); Write-Output 'parsed'"
    )
    result = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "parsed" in result.stdout


@requires_windows
def test_upgrade_keeps_explicitly_disabled_models(tmp_path: Path) -> None:
    root = tmp_path / "BrewRoot"
    settings_file = tmp_path / "settings.example"
    settings_file.write_text(
        "BREW_SUMMARY_MODEL=\nBREW_VISION_MODEL=\n",
        encoding="utf-8",
    )
    result = _run_dry_run("-Root", str(root), "-SettingsPath", str(settings_file))
    output = _combined_output(result)
    assert result.returncode == 0, output
    lines = [line.strip() for line in output.splitlines()]
    assert "BREW_SUMMARY_MODEL=" in lines
    assert "BREW_VISION_MODEL=" in lines
    assert not root.exists()


@requires_windows
@pytest.mark.parametrize("args,mode", [([], "local"), (["-AccessMode", "token"], "token")])
def test_upgrade_preserves_binding(tmp_path, args, mode):
    cfg = tmp_path / "settings.example"
    data = (
        "BREW_HOST=::1\nBREW_PORT=18011\nBREW_ACCESS_MODE=local\n"
        "BREW_BUSINESS_TOKEN=sample-private\nBREW_SUMMARY_MODEL=\n"
    )
    cfg.write_text(data)
    result = _run_dry_run("-Root", str(tmp_path / "root"), "-SettingsPath", str(cfg), *args)
    output = _combined_output(result)
    assert result.returncode == 0, output
    assert f"BREW_ACCESS_MODE={mode}" in output
    assert "http://[::1]:18011/v1/health" in output
    assert "sample-private" not in output
    assert cfg.read_text() == data


@requires_windows
@pytest.mark.parametrize("invalid", [
    "BREW_ACCESS_MODE=local",
    "BREW_ACCESS_MODE=unsafe",
    "BREW_BUSINESS_TOKEN=",
    "BREW_ACCESS_MODE=trusted_network",
    *["BREW_ACCESS_MODE=trusted_network\nBREW_TRUSTED_IP=" + ip for ip in (
        "0.0.0.0", "192.0.2.0/24", "::1", "1", "192.0.02.1", "::ffff:192.0.2.1",
    )],
])
def test_reject_invalid_access_before_install(tmp_path, invalid):
    cfg = tmp_path / "settings.example"
    cfg.write_text(invalid)
    result = _run_dry_run("-Root", str(tmp_path / "root"), "-SettingsPath", str(cfg))
    assert result.returncode != 0
    assert "BREW_" in _combined_output(result)
    assert cfg.read_text() == invalid


@requires_windows
def test_explicit_trust_does_not_print_source_or_modify_settings(tmp_path):
    cfg = tmp_path / "settings.example"
    cfg.write_text("BREW_ACCESS_MODE=token\n")
    result = _run_dry_run(
        "-Root", str(tmp_path / "root"), "-SettingsPath", str(cfg),
        "-AccessMode", "trusted_network", "-TrustedIp", "192.0.2.5",
    )
    output = _combined_output(result)
    assert result.returncode == 0, output
    assert "BREW_ACCESS_MODE=trusted_network" in output
    assert "192.0.2.5" not in output
    assert cfg.read_text() == "BREW_ACCESS_MODE=token\n"


@requires_windows
@pytest.mark.parametrize("key", ["BREW_DATA_DIR", "BREW_SECRETS_DIR", "BREW_LOG_DIR"])
def test_rollback_refuses_to_reset_custom_layout_before_stop(tmp_path, key):
    cfg = tmp_path / "settings.example"
    original = f"BREW_ACCESS_MODE=local\nBREW_HOST=::1\n{key}={tmp_path / 'custom'}\n"
    cfg.write_text(original, encoding="utf-8")
    result = _run_dry_run(
        "-Root", str(tmp_path / "root"), "-SettingsPath", str(cfg), "-AccessMode", "token",
    )
    output = _combined_output(result)
    assert result.returncode != 0
    assert key in output
    assert "Stopping a previously installed service" not in output
    assert cfg.read_text(encoding="utf-8") == original


@requires_windows
@pytest.mark.parametrize("change", ["rotate", "create", "remove", "keep", "new"])
def test_install_only_writes_unchanged_settings(tmp_path, change, monkeypatch):
    from brew.config import Settings

    cfg = tmp_path / "settings.example"
    if change not in {"create", "new"}:
        cfg.write_text(
            "BREW_API_TOKEN=sample-old\n"
            "BREW_DATA_DIR=data\nBREW_HOST=127.0.0.1\n"
            'BREW_OPENCODE_BASE="  kept  "\n'
            "BREW_ACCESS_MODE='local'\n"
            'Keys="custom field"\n'
            'CUSTOM = "  kept  "\n'
            "BREW_OPENCODE_API_KEY='\"inside\"'\n",
            encoding="utf-8",
        )
    command = """
        $ErrorActionPreference = 'Stop'
        . ./deploy/settings-file.ps1
        $path = $env:TEST_FILE
        $snapshot = Read-EnvFile -Path $path
        $values = $snapshot.Values
        $values['BREW_ACCESS_MODE'] = 'token'
        if ($env:CHANGE -in 'rotate','create') {
            [IO.File]::WriteAllText($path, 'BREW_API_TOKEN=sample-new')
        }
        if ($env:CHANGE -eq 'remove') { [IO.File]::Delete($path) }
        Write-EnvFile -Path $path -Snapshot $snapshot
    """
    result = subprocess.run(
        [_require_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "Bypass", "-Command", command],
        cwd=REPO_ROOT, env=dict(_clean_environment(), TEST_FILE=str(cfg), CHANGE=change),
        capture_output=True, timeout=30,
    )
    if change in {"keep", "new"}:
        assert result.returncode == 0, result.stderr
        assert "BREW_ACCESS_MODE=token" in cfg.read_text()
        if change == "keep":
            resulting = cfg.read_text()
            assert "BREW_API_TOKEN=sample-old" in resulting
            assert "BREW_ACCESS_MODE='local'" not in resulting
            for name in list(os.environ):
                if name.startswith("BREW_"):
                    monkeypatch.delenv(name)
            monkeypatch.setenv("BREW_SETTINGS_FILE", str(cfg))
            settings = Settings.from_env()
            assert settings.opencode_base == "  kept  "
            assert settings.opencode_api_key == '"inside"'
            assert 'Keys="custom field"\n' in resulting
            assert 'CUSTOM = "  kept  "\n' in resulting
    else:
        assert result.returncode != 0
        if change == "remove":
            assert not cfg.exists()
        else:
            assert cfg.read_text() == "BREW_API_TOKEN=sample-new"


@requires_windows
def test_stale_bind_rejected_before_service_stop(tmp_path):
    cfg = tmp_path / "settings.example"
    cfg.write_text("BREW_HOST=192.0.2.8\n")
    command = """
        $ErrorActionPreference = 'Stop'
        function Get-NetIPAddress { [pscustomobject]@{IPAddress='192.0.2.9'} }
        & ./deploy/install.ps1 -DryRun -SettingsPath $env:TEST_FILE -Root $env:TEST_ROOT
    """
    result = subprocess.run(
        [_require_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
         "Bypass", "-Command", command],
        cwd=REPO_ROOT, env=dict(_clean_environment(), TEST_FILE=str(cfg), TEST_ROOT=str(tmp_path)),
        capture_output=True, timeout=30,
    )
    assert result.returncode != 0
    assert b"BREW_HOST" in result.stderr
    assert b"Stopping a previously installed service" not in result.stdout
    assert cfg.read_text() == "BREW_HOST=192.0.2.8\n"


@requires_windows
@pytest.mark.parametrize("case", ["wrong-owner", "ok", "ok6", "redirect", "reused-pid"])
def test_health_only_authorizes_service_connection(case):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    requests = []
    ipv6 = case == "ok6"

    class LoopbackServer(HTTPServer):
        address_family = socket.AF_INET6 if ipv6 else socket.AF_INET

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            if case == "redirect" and self.path == "/v1/health":
                self.send_response(307)
                self.send_header("Location", "/other")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *args):
            pass

    command = """
        $ErrorActionPreference = 'Stop'
        Set-StrictMode -Version 2.0
        . ./deploy/service-health.ps1
        function Get-CimInstance {
            param($ClassName, $Filter, $Property)
            if ($ClassName -eq 'Win32_Service') {
                return [pscustomobject]@{Name='Example'; State='Running'; ProcessId=42}
            }
            if ($ClassName -ne 'Win32_Process') { throw 'Unexpected lookup' }
            if ($Filter -eq "ProcessId=$env:SERVER_PID") {
                return [pscustomobject]@{
                    ParentProcessId=42; CreationDate=[datetime]'2024-01-02'
                }
            }
            if ($Filter -eq 'ProcessId=42') {
                return [pscustomobject]@{
                    ExecutablePath='example.exe'; CreationDate=[datetime]$env:TEST_DATE
                }
            }
        }
        $url = "http://$($env:TEST_HOST):$env:TEST_PORT"
        [Net.WebRequest]::DefaultWebProxy = [Net.WebProxy]::new($url, $false)
        $result = Wait-BrewHealth -Url "$url/v1/health" -Token sample -TimeoutSeconds 2 -Name Example -WinSwExecutable example.exe
        $result.status
    """
    with LoopbackServer(("::1" if ipv6 else "127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run(
                [_require_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                 "Bypass", "-Command", command],
                cwd=REPO_ROOT, env=dict(
                    _clean_environment(), TEST_HOST="[::1]" if ipv6 else "127.0.0.1",
                    TEST_DATE="2025-01-01" if case == "reused-pid" else "2024-01-01",
                    TEST_PORT=str(server.server_port),
                    SERVER_PID="0" if case == "wrong-owner" else str(os.getpid()),
                ),
                capture_output=True, timeout=30,
            )
        finally:
            server.shutdown()
            thread.join()
    if case in ("wrong-owner", "reused-pid"):
        assert requests == []
    else:
        assert requests and set(requests) == {("/v1/health", "Bearer sample")}
    if case in ("ok", "ok6"):
        assert result.returncode == 0 and b"ok" in result.stdout, result.stderr
    else:
        assert result.returncode != 0


@requires_windows
@pytest.mark.parametrize("policy,reason", [
    ("\ufeffBREW_ACCESS_MODE=local", "BOM"),
    *[(f"BREW_ACCESS_MODE=local\n# prior mode{sep}BREW_ACCESS_MODE=token", "separator")
      for sep in "\v\f\x1c\x1d\x1e\x85\u2028\u2029"],
    ("BREW_ACCESS_MODE=local\n\x1fBREW_ACCESS_MODE=token", "separator"),
])
def test_upgrade_rejects_ambiguous_settings(tmp_path, monkeypatch, policy, reason):
    from brew.config import Settings

    root = tmp_path / "root"
    cfg = tmp_path / "settings.example"
    original = (
        f"{policy}\n"
        "BREW_HOST=127.0.0.1\nBREW_API_TOKEN=sample-private\n"
    ).encode("utf-8")
    cfg.write_bytes(original)
    for key in list(os.environ):
        if key.startswith("BREW_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BREW_SETTINGS_FILE", str(cfg))
    monkeypatch.setenv("BREW_DATA_DIR", str(root / "data"))
    assert Settings.from_env().access_mode == "token"

    result = _run_dry_run("-Root", str(root), "-SettingsPath", str(cfg))
    output = _combined_output(result)
    assert result.returncode != 0
    assert reason in output
    assert "Stop and remove the existing" not in output
    assert "sample-private" not in output
    assert cfg.read_bytes() == original
    assert not root.exists()

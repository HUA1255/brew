"""Settings, loaded from the environment (and an optional settings file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_REQUIRED = ("BREW_API_TOKEN", "BREW_DATA_DIR")


def _read_env_file(path: Path) -> dict[str, str]:
    """Parse a ``KEY=VALUE`` file, skipping blank lines and ``#`` comments."""
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


@dataclass(frozen=True)
class Settings:
    """Immutable configuration for one running Brew instance."""

    api_token: str = field(repr=False)
    data_dir: Path
    secrets_dir: Path
    db_path: Path
    cookie_file: Path
    opencode_base: str
    opencode_api_key: str
    summary_model: str
    vision_model: str
    http_timeout: float
    retention_days: int
    xhs_min_interval: float
    retention_interval: float
    host: str
    port: int
    commit: str | None
    log_dir: Path | None = None
    wechat_min_interval: float = 6.0
    x_min_interval: float = 6.0
    x_api_base: str = "https://api.fxtwitter.com"
    x_api_host: str | None = None
    x_media_proxy: str | None = field(default=None, repr=False)
    search_provider: str = "tavily"
    search_api_key: str = field(default="", repr=False)
    business_token: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.api_token.strip():
            raise RuntimeError("BREW_API_TOKEN must not be blank")
        token = self.business_token
        if token is not None and (
            not token or not token.isascii() or not token.isprintable()
            or " " in token or token == self.api_token.strip()
        ):
            raise RuntimeError("BREW_BUSINESS_TOKEN must be a distinct, nonempty Bearer token")

    @property
    def summary_configured(self) -> bool:
        return bool(self.opencode_api_key.strip() and self.summary_model.strip())

    @property
    def vision_configured(self) -> bool:
        return bool(self.opencode_api_key.strip() and self.vision_model.strip())

    @property
    def search_configured(self) -> bool:
        return self.search_provider == "tavily" and bool(self.search_api_key.strip())

    @classmethod
    def from_env(cls) -> "Settings":
        values: dict[str, str] = {}
        settings_file = os.environ.get("BREW_SETTINGS_FILE")
        if settings_file:
            values = _read_env_file(Path(settings_file))
        else:
            root = os.environ.get("BREW_ROOT")
            if root:
                values = _read_env_file(Path(root) / "secrets" / "settings.env")

        def get(name: str, default: str | None = None) -> str | None:
            if name in os.environ:
                return os.environ[name]
            if name in values:
                return values[name]
            return default

        missing = [name for name in _REQUIRED if not (get(name) or "").strip()]
        if missing:
            raise RuntimeError("缺少环境变量 " + "、".join(missing))

        data_dir = Path(get("BREW_DATA_DIR") or "")
        secrets_dir = Path(get("BREW_SECRETS_DIR") or (data_dir.parent / "secrets"))
        db_path = Path(get("BREW_DB_PATH") or (data_dir / "brew.db"))
        cookie_file = Path(
            get("BREW_COOKIE_FILE") or (secrets_dir / "xiaohongshu-cookies.txt")
        )
        log_dir = Path(get("BREW_LOG_DIR") or (data_dir.parent / "logs"))
        commit = get("BREW_GIT_COMMIT")

        return cls(
            api_token=get("BREW_API_TOKEN") or "",
            business_token=get("BREW_BUSINESS_TOKEN"),
            data_dir=data_dir,
            secrets_dir=secrets_dir,
            db_path=db_path,
            cookie_file=cookie_file,
            opencode_base=get("BREW_OPENCODE_BASE") or "https://opencode.ai",
            opencode_api_key=get("BREW_OPENCODE_API_KEY") or "",
            summary_model=(get("BREW_SUMMARY_MODEL", "deepseek-v4.1-flash") or "").strip(),
            vision_model=(get("BREW_VISION_MODEL", "qwen-vl-max") or "").strip(),
            http_timeout=float(get("BREW_HTTP_TIMEOUT") or "120"),
            retention_days=int(get("BREW_RETENTION_DAYS") or "30"),
            xhs_min_interval=float(get("BREW_XHS_MIN_INTERVAL") or "6.0"),
            retention_interval=float(get("BREW_RETENTION_INTERVAL") or "3600"),
            host=get("BREW_HOST") or "0.0.0.0",
            port=int(get("BREW_PORT") or "17498"),
            commit=commit or None,
            log_dir=log_dir,
            x_min_interval=float(get("BREW_X_MIN_INTERVAL") or "6"),
            x_api_base=get("BREW_X_API_BASE") or "https://api.fxtwitter.com",
            search_provider=(get("BREW_SEARCH_PROVIDER") or "tavily").strip().lower(),
            search_api_key=(get("BREW_SEARCH_API_KEY") or "").strip(),
            x_api_host=get("BREW_X_API_HOST") or None,
            x_media_proxy=(get("BREW_X_MEDIA_PROXY") or "").strip() or None,
            wechat_min_interval=float(get("BREW_WECHAT_MIN_INTERVAL") or "6"),
        )

    @classmethod
    def for_openapi(cls) -> "Settings":
        """Settings used only to render the committed OpenAPI snapshot."""
        return cls(
            api_token="openapi-token",
            data_dir=Path("data"),
            secrets_dir=Path("secrets"),
            db_path=Path("data") / "brew.db",
            cookie_file=Path("secrets") / "xiaohongshu-cookies.txt",
            opencode_base="https://opencode.ai",
            opencode_api_key="openapi-key",
            summary_model="deepseek-v4.1-flash",
            vision_model="qwen-vl-max",
            http_timeout=120.0,
            retention_days=30,
            xhs_min_interval=6.0,
            retention_interval=3600.0,
            host="0.0.0.0",
            port=17498,
            commit=None,
            log_dir=Path("logs"),
        )

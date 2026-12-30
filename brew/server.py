"""``python -m brew.server``: run Brew with uvicorn."""

from __future__ import annotations

import argparse

import uvicorn

from brew.app import create_app
from brew.config import Settings
from brew.logging_setup import setup_logging


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m brew.server")
    parser.add_argument("--host", default=None, help="bind address (default: BREW_HOST)")
    parser.add_argument("--port", type=int, default=None, help="port (default: BREW_PORT)")
    args = parser.parse_args(argv)

    settings = Settings.from_env(host=args.host)
    setup_logging(settings.log_dir or (settings.data_dir.parent / "logs"))
    app = create_app(settings)
    uvicorn.run(
        app,
        host=settings.host,
        # Authorization depends on the direct peer, even with FORWARDED_ALLOW_IPS set.
        proxy_headers=False,
        port=args.port if args.port is not None else settings.port,
        log_config=None,
        # Uvicorn includes the raw query even when auth rejects the request.
        access_log=False,
    )


if __name__ == "__main__":
    main()

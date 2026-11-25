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

    settings = Settings.from_env()
    setup_logging(settings.log_dir)
    app = create_app(settings)
    uvicorn.run(
        app,
        host=args.host or settings.host,
        port=args.port or settings.port,
        log_config=None,
    )


if __name__ == "__main__":
    main()

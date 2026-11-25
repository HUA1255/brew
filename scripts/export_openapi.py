"""Regenerate the committed ``openapi.json`` snapshot."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from brew.app import create_app  # noqa: E402
from brew.config import Settings  # noqa: E402


def main() -> None:
    schema = create_app(Settings.for_openapi()).openapi()
    text = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    (ROOT / "openapi.json").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

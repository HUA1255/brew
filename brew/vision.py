"""Read text off images with a cloud vision model (job kind ``read_images``).

The prompt strings are migrated verbatim from home's summarizer at
``F:\\ZcodeProjects\\DSHdesktop\\home\\src\\home_service\\summarizer.py``
(commit ``0c85130``); the tests assert the exact text.
"""

from __future__ import annotations

import base64

from brew.store import FileRecord
from brew.summary import extract_json_object

READ_PROMPT = (
    "你是读图助手。请读出图片上的文字，并概述图片内容。\n"
    '只输出 JSON，格式为 {"text": "图上的文字，没有就空字符串", '
    '"description": "一句话描述图片内容"}，不要输出其他内容。'
)
READ_SYSTEM = "你只负责读图，回复必须是一个 JSON 对象。"


def is_image(record: FileRecord) -> bool:
    """Whether a collected file can be handed to the vision model."""
    return bool(record.content_type) and record.content_type.startswith("image/")


def image_data_url(record: FileRecord, payload: bytes) -> str:
    mime = record.content_type or "application/octet-stream"
    encoded = base64.b64encode(payload).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def parse_vision_reply(reply: str) -> tuple[str, str] | None:
    """Return ``(text, description)`` or None when the reply is unusable."""
    data = extract_json_object(reply)
    if data is None:
        return None
    text = data.get("text")
    description = data.get("description")
    if not isinstance(text, str) or not isinstance(description, str):
        return None
    return text, description


def build_material(images: list[dict]) -> str:
    """One ``## 图 N`` block per image, in result order."""
    blocks = [
        f"## 图 {position}\n文字：{image['text']}\n内容：{image['description']}"
        for position, image in enumerate(images, start=1)
    ]
    return "\n\n".join(blocks)

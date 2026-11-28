"""Read text off images with a cloud vision model (job kind ``read_images``).

The prompt strings are migrated verbatim from home's summarizer at
``F:\\ZcodeProjects\\DSHdesktop\\home\\src\\home_service\\summarizer.py``
(commit ``0c85130``); the tests assert the exact text.
"""

from __future__ import annotations

import base64
import io

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from brew.store import FileRecord
from brew.summary import extract_json_object

# Xiaohongshu serves some notes as HEIC. Registering the opener makes Pillow
# decode HEIC/HEIF (and AVIF when libheif supports it) instead of passing the
# bytes through to a gateway that only accepts webp/png/jpeg/gif.
register_heif_opener()

# The vision gateway rejects anything outside this list, and very large
# payloads; both get decoded and re-encoded as JPEG before the call.
SUPPORTED_IMAGE_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif"}
)
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_SIDE = 4096
JPEG_QUALITY = 85


class ImageConversionError(Exception):
    """A collected image cannot be turned into a model-supported format."""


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
    """Encode a collected file as a data URL the vision gateway accepts.

    HEIC/AVIF and oversized images are decoded and re-encoded as JPEG. A file
    that cannot be decoded raises ``ImageConversionError`` so the worker can
    mark only that image as failed.
    """
    mime = (record.content_type or "").lower()
    if (
        mime not in SUPPORTED_IMAGE_TYPES
        or len(payload) > MAX_IMAGE_BYTES
        or _exceeds_side_limit(payload)
    ):
        payload = _convert_to_jpeg(payload)
        mime = "image/jpeg"
    encoded = base64.b64encode(payload).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _exceeds_side_limit(payload: bytes) -> bool:
    """True when a supported image's pixels exceed the resize threshold.

    Invalid test payloads and corrupt files are left to the gateway: guessing
    a failure here would drop images that the model might still accept.
    """
    try:
        with Image.open(io.BytesIO(payload)) as image:
            return max(image.size) > MAX_IMAGE_SIDE
    except Exception:
        return False


def _convert_to_jpeg(payload: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(payload)) as opened:
            image = ImageOps.exif_transpose(opened)
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.LANCZOS)
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, (255, 255, 255))
                background.paste(image, mask=image.split()[-1])
                image = background
            else:
                image = image.convert("RGB")
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            return buffer.getvalue()
    except Exception as exc:
        raise ImageConversionError(f"图片无法解码（格式不支持或文件损坏）：{exc}") from exc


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
    """One ``## 图 N`` block per readable image, renumbered in result order."""
    blocks = [
        f"## 图 {position}\n文字：{image['text']}\n内容：{image['description']}"
        for position, image in enumerate(
            (image for image in images if not image.get("error_code")), start=1
        )
    ]
    return "\n\n".join(blocks)

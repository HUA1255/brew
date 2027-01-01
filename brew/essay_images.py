"""Select, stage and position optional illustrations for a finished essay."""

import hashlib
import re
import uuid
from collections import Counter
from dataclasses import dataclass

from brew.collect import extension_for, staging_dir
from brew.sources import fetch_image
from brew.store import FileRecord

MARKER = re.compile(r"!\[\]\(image:([0-9]{1,3})\)")


@dataclass
class Illustration:
    record: FileRecord
    reference: int
    caption: str
    marker: str


def _caption(value):
    if not isinstance(value, str):
        return ""
    text = value[:1000].encode("utf-8", "ignore").decode()
    text = re.sub(r"<[^>]*>|\[\d+\]|\]\([^)]*\)|(?:\w+://|www\.)\S+", "", text, flags=re.I)
    text = re.sub(r"[\[\]*_~#>!|\\\x60]", "", text)
    return " ".join(text.split())[:120]


def _choices(selection, candidates, result):
    if not isinstance(selection, list):
        return
    cited = {r["url"]: r["n"] for r in result["references"]}
    markers = Counter(MARKER.findall(result["markdown"]))
    for marker, count in markers.items():
        if count != 1:
            continue
        index = int(marker) - 1
        if not 0 <= index < len(selection):
            continue
        item = selection[index]
        if not isinstance(item, dict) or type(item.get("id")) is not int:
            continue
        if item["id"] not in candidates:
            continue
        url, photo = candidates[item["id"]]
        if url not in cited:
            continue
        label = _caption(item.get("caption")) or _caption(photo.caption) or _caption(photo.alt)
        yield photo, cited[url], label or "资料配图", marker


def _layout(markdown, pictures):
    if not MARKER.search(markdown):
        return markdown
    numbers = {p.marker: n for n, p in enumerate(pictures, 1)}

    def replace(match):
        n = numbers.get(match[1])
        return f"\n\n![](image:{n})\n\n" if n and n > 1 else ""

    body = re.sub(r"\n(?:[ \t]*\n)+", "\n\n", MARKER.sub(replace, markdown)).strip()
    return "![](image:1)\n\n" + body if pictures else body


async def illustrate(result, selection, candidates, transport, data_dir, job_id, clock):
    folder = staging_dir(data_dir, job_id)
    pictures = []

    def save(data, mime, reference, caption, marker):
        digest = hashlib.sha256(data).hexdigest()
        if any(p.record.sha256 == digest for p in pictures):
            return
        filename = f"{len(pictures) + 1:02d}" + extension_for(mime)
        path = folder / filename
        record = FileRecord(str(uuid.uuid4()), job_id, filename, mime, len(data),
                            digest, str(path), clock().isoformat())
        folder.mkdir(parents=True, exist_ok=True)
        try:
            path.write_bytes(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        pictures.append(Illustration(record, reference, caption, marker))

    choices = _choices(selection, candidates, result)
    attempted = set()
    for photo, ref, caption, position in choices:
        if len(pictures) >= 4:
            break
        for url in (photo.url, photo.fallback_url):
            if not url or url in attempted or len(attempted) >= 8:
                break
            attempted.add(url)
            try:
                data, mime = await fetch_image(url, transport)
            except Exception:
                continue
            try:
                save(data, mime, ref, caption, position)
            except OSError:
                pass
            break

    def build_result(saved):
        published = [p for p in pictures if p.record.id in saved]
        return {
            **result,
            "markdown": _layout(result["markdown"], published),
            "images": [
                {"file_id": p.record.id, "caption": p.caption, "reference": p.reference}
                for p in published
            ],
            "files": [p.record.public() for p in published],
        }

    return [p.record for p in pictures], build_result

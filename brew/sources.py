"""Fetch untrusted search results without sending credentials or trusting redirects."""

import asyncio
import io
import ipaddress
import re
import socket
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from lxml import etree, html
from PIL import Image

from brew.vision import SUPPORTED_IMAGE_TYPES

MAX_BYTES = 5 * 1024 * 1024
IMAGE_BYTES = 8 * 1024 * 1024
IMAGE_PIXELS = 24_000_000
MAX_REDIRECTS = 5
PAGE_SECONDS = 20
EXCERPT = 6000


@dataclass(frozen=True)
class Photo:
    url: str
    alt: str
    caption: str
    nearby: str
    width: int | None
    height: int | None
    fallback_url: str | None = None


@dataclass(frozen=True)
class Source:
    url: str
    title: str
    site: str
    author: str | None
    published_at: str | None
    accessed_at: str
    text: str
    images: tuple[Photo, ...] = ()


def _width_candidates(srcset):
    # HTML consumes a URL up to ASCII whitespace. Only trailing commas
    # separate descriptorless candidates; embedded commas belong to the URL.
    space = " \t\n\f\r"
    pos = 0
    while pos < len(srcset):
        if srcset[pos] in space + ",":
            pos += 1
            continue
        start = pos
        while pos < len(srcset) and srcset[pos] not in space:
            pos += 1
        raw = srcset[start:pos]
        if raw.endswith(","):
            continue
        start = pos
        while pos < len(srcset) and srcset[pos] != ",":
            if srcset[pos] == "(":
                pos = srcset.find(")", pos)
                if pos < 0:
                    return
            pos += 1
        descriptor = srcset[start:pos].strip(space)
        match = re.fullmatch(r"0*([1-9][0-9]{0,3})w", descriptor)
        if match and int(match[1]) <= 2000:
            yield int(match[1]), raw


def _photos(root, url, meta, title):
    found = {}

    def photo_url(raw, alt, labels):
        if not raw or len(raw) > 4096:
            return
        try:
            link = url.join(raw.strip()).copy_with(fragment=None)
        except (httpx.InvalidURL, ValueError):
            return
        if link.scheme not in {"http", "https"} or link.userinfo or not link.host:
            return
        if re.search(
            r"(?i)(?<![a-z])(logo|icons?|avatar|favicon|banner|ads?|advertisement|"
            r"sponsored|placeholder|decorative|emoji|pixel|sprite|tracking)(?![a-z])|头像|广告|图标|占位图|装饰图|\.svg",
            f"{link.path} {labels} {alt}",
        ):
            return
        return str(link)

    def add(raw, alt, caption, nearby, width, height, labels="", srcsets=()):
        w, h = [int(v) if re.fullmatch("[0-9]{1,6}", v or "") else None
                for v in (width, height)]
        if (w is not None and w < 200) or (h is not None and h < 120):
            return
        original = photo_url(raw, alt, labels)
        link = original
        best = 0
        for srcset in srcsets:
            for size, candidate in _width_candidates(srcset):
                if size > best and (resolved := photo_url(candidate, alt, labels)):
                    best, link = size, resolved
        if best and (w is None or best > w):
            h = round(h * best / w) if w and h else None
            w = best
        if link:
            fallback = original if link != original else None
            found.setdefault(link, Photo(link, alt[:120], caption[:160], nearby[:200], w, h, fallback))

    for img in root.iter("img"):
        if len(found) >= 5:
            break
        block = next(img.iterancestors("figure"), img.getparent())
        neighbors = (block.getprevious(), block, block.getnext())
        nearby = " ".join(" ".join(
            n.text_content()[:300] for n in neighbors if isinstance(n, html.HtmlElement)
        ).split())
        labels = " ".join(
            node.get(k, "") for node in (img, *img.iterancestors()) for k in ("class", "id")
        )
        add(img.get("data-src") or img.get("data-original") or img.get("src"),
            img.get("alt", ""), block.xpath("string(.//figcaption)") or img.get("title", ""),
            nearby, img.get("width"), img.get("height"), labels,
            (img.get("srcset", ""), img.get("data-srcset", "")))
    add(meta.get("og:image"), meta.get("og:image:alt", ""), "", title,
        meta.get("og:image:width"), meta.get("og:image:height"))
    return tuple(found.values())


async def _public_ip(host: str, port: int) -> str:
    answers = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    addresses = [ipaddress.ip_address(answer[4][0]) for answer in answers]
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or (ip.version == 6 and (ip.is_site_local or ip.sixtofour or ip.teredo))
        for ip in addresses
    ):
        raise ValueError("not a public destination")
    return str(min(addresses, key=lambda ip: ip.version))


async def _download(url: httpx.URL, transport, *, image=False):
    limit = IMAGE_BYTES if image else MAX_BYTES
    for hop in range(MAX_REDIRECTS + 1):
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or "%" in url.host
        ):
            raise ValueError("unsupported URL")
        host = url.raw_host.decode("ascii")
        address = await _public_ip(
            host, url.port or (443 if url.scheme == "https" else 80)
        )
        # Connect by checked IP. Keep hostname verification and the original
        # authority, without a second DNS lookup or a proxy resolving it again.
        async with (
            httpx.AsyncClient(
                transport=transport, trust_env=False, timeout=PAGE_SECONDS
            ) as client,
            client.stream(
                "GET",
                url.copy_with(host=address),
                headers={
                    "Host": url.netloc.decode("ascii"),
                    "Accept-Encoding": "identity",
                },
                extensions={"sni_hostname": host},
            ) as response,
        ):
            if response.has_redirect_location:
                if hop == MAX_REDIRECTS:
                    raise ValueError("redirect limit")
                url = url.join(response.headers["location"]).copy_with(fragment=None)
                continue
            response.raise_for_status()
            mime = (
                response.headers.get("content-type", "").split(";")[0].strip().lower()
            )
            if image:
                if mime not in SUPPORTED_IMAGE_TYPES:
                    raise ValueError("unsupported image type")
            elif mime not in {"text/html", "application/xhtml+xml"}:
                raise ValueError("not HTML")
            if (
                response.headers.get("content-encoding", "identity").lower()
                != "identity"
            ):
                raise ValueError("unsupported encoding")
            if int(response.headers.get("content-length", "0")) > limit:
                raise ValueError("page too large")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > limit:
                    raise ValueError("page too large")
                data.extend(chunk)
            return url, bytes(data), mime if image else response.charset_encoding
    raise ValueError("redirect limit")


def validate_image(data: bytes, mime: str):
    if len(data) > IMAGE_BYTES or mime not in SUPPORTED_IMAGE_TYPES:
        raise ValueError("unsupported image")
    with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "GIF"]) as im:
        if im.get_format_mimetype() != mime or im.width < 200 or im.height < 120:
            raise ValueError("wrong type or too small")
        pixels = 0
        for frame in range(201):
            try:
                im.seek(frame)
            except EOFError:
                return
            pixels += im.width * im.height
            if pixels > IMAGE_PIXELS or frame == 200:
                raise ValueError("oversized animation or image")
            im.load()


async def fetch_image(url: str, transport=None):
    async with asyncio.timeout(PAGE_SECONDS):
        _, data, mime = await _download(httpx.URL(url), transport, image=True)
        await asyncio.to_thread(validate_image, data, mime)
        return data, mime


def _extract(url: httpx.URL, body: bytes, charset: str | None) -> Source:
    if not charset:
        match = re.search(
            rb"""charset\s*=\s*["']?([\w.-]+)""", body[:4096], re.IGNORECASE
        )
        charset = match[1].decode("ascii") if match else "utf-8"
    page = html.fromstring(
        body.decode(charset, "replace"), parser=html.HTMLParser(no_network=True)
    )
    meta = {
        (tag.get("property") or tag.get("name") or "").lower(): tag.get(
            "content"
        ).strip()
        for tag in page.xpath("//meta[@content]")
    }
    title = (
        page.xpath("string(//title)")
        or meta.get("og:title")
        or page.xpath("string(//h1)")
    ).strip()
    for tag in page.xpath(
        "//nav|//aside|//footer|//script|//style|//noscript|//form|//iframe|//*[@hidden]"
    ):
        if tag.getparent() is not None:
            tag.drop_tree()
    for tag in page.xpath("//*[@class or @id or @role]"):
        labels = " ".join(tag.get(k, "") for k in ("class", "id", "role"))
        if tag.getparent() is not None and re.search(
            r"\b(ad|ads|advertisement|navigation|sidebar|advert|sponsored)\b",
            labels,
            re.IGNORECASE,
        ):
            tag.drop_tree()
    roots = page.xpath("//article") or page.xpath("//main") or page.xpath("//body")
    text = ""
    for root in roots:
        candidate = " ".join(" ".join(root.itertext()).split())
        if len(candidate) > len(text):
            text = candidate
            article = root
    if not text or not title:
        raise ValueError("missing title or body")
    return Source(
        url=str(url),
        title=title,
        site=meta.get("og:site_name") or url.host,
        author=meta.get("author") or None,
        published_at=meta.get("article:published_time")
        or page.xpath("string(//time/@datetime)")
        or None,
        accessed_at=datetime.now(UTC).isoformat(),
        text=text[:EXCERPT],
        images=_photos(article, url, meta, title),
    )


async def fetch_sources(urls: list[str], transport=None) -> list[Source]:
    limit = asyncio.Semaphore(5)

    async def fetch(raw):
        async with limit:
            try:
                async with asyncio.timeout(PAGE_SECONDS):
                    page = await _download(httpx.URL(raw), transport)
                    return await asyncio.to_thread(_extract, *page)
            except (
                httpx.HTTPError,
                httpx.InvalidURL,
                OSError,
                ValueError,
                LookupError,
                etree.LxmlError,
            ):
                return None

    pages = await asyncio.gather(*(fetch(url) for url in urls))
    unique = {}
    for page in pages:
        if page:
            unique.setdefault(page.url, page)
    return list(unique.values())

"""Fetch untrusted search results without sending credentials or trusting redirects."""

import asyncio
import ipaddress
import re
import socket
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from lxml import etree, html

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 5
PAGE_SECONDS = 20
EXCERPT = 6000


@dataclass(frozen=True)
class Source:
    url: str
    title: str
    site: str
    author: str | None
    published_at: str | None
    accessed_at: str
    text: str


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


async def _download(url: httpx.URL, transport) -> tuple[httpx.URL, bytes, str | None]:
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
            if mime not in {"text/html", "application/xhtml+xml"}:
                raise ValueError("not HTML")
            if (
                response.headers.get("content-encoding", "identity").lower()
                != "identity"
            ):
                raise ValueError("unsupported encoding")
            if int(response.headers.get("content-length", "0")) > MAX_BYTES:
                raise ValueError("page too large")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > MAX_BYTES:
                    raise ValueError("page too large")
                data.extend(chunk)
            return url, bytes(data), response.charset_encoding
    raise ValueError("redirect limit")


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

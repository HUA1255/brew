"""Anonymous graphic sources shared by the resolve route and collect worker."""

import re
from collections import OrderedDict
from threading import Lock
from urllib.parse import urlsplit

import httpx

from brew import wechat, xposts
from brew.api.schemas import WechatArticle, XPost
from brew.config import Settings
from brew.errors import ApiError
from brew.xhs.client import PageRateLimiter

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"


class GraphicLinks:
    def __init__(self, settings: Settings, transport=None):
        self.settings = settings
        self.transport = transport
        self.x = PageRateLimiter(settings.x_min_interval)
        self.wechat = PageRateLimiter(settings.wechat_min_interval)
        self._wechat_short: OrderedDict[str, str] = OrderedDict()
        self._wechat_lock = Lock()

    async def get(
        self, url: str, *, proxy: str | None = None, **headers
    ) -> httpx.Response:
        # Each worker job runs on its own loop. Never share a pool or cookie jar.
        async with httpx.AsyncClient(
            timeout=self.settings.http_timeout,
            transport=self.transport,
            proxy=proxy,
            headers={"User-Agent": UA, **headers},
        ) as client:
            return await client.get(url)

    async def resolve(self, raw: str) -> WechatArticle | XPost | None:
        match = re.search(r"https?://mp\.weixin\.qq\.com/[^\s，。！？）<>]+", raw)
        url = match[0] if match else raw.strip()
        try:
            parts = urlsplit(url if "://" in url else "https://" + url)
        except ValueError:
            raise ApiError(400, "链接格式无效", "INVALID_URL", "resolve") from None
        try:
            if parts.scheme not in {"http", "https"}:
                raise ApiError(400, "链接格式无效", "INVALID_URL", "resolve")
            if parts.netloc.lower() in xposts.HOSTS:
                return await xposts.resolve(parts.path, self.settings, self.x, self.get)
            if parts.netloc.lower() == "mp.weixin.qq.com":
                url = wechat.article_url(parts)
                await self.wechat.wait()
                # WeChat can require verification for the long form of a public
                # short link. Share only the URL mapping across worker loops.
                with self._wechat_lock:
                    url = self._wechat_short.get(url, url)
                page = await self.get(url)
                if page.is_redirect and re.search(
                    "captcha|verify|secitptpage|wappoc_appmsgcaptcha",
                    page.headers.get("location", ""),
                    re.IGNORECASE,
                ):
                    raise ApiError(
                        503, "公众号需要验证", "WECHAT_VERIFICATION", "resolve"
                    )
                article = wechat.parse(page)
                if url.startswith(wechat.SITE + "/s/") and article.canonical_url != url:
                    with self._wechat_lock:
                        self._wechat_short[article.canonical_url] = url
                        self._wechat_short.move_to_end(article.canonical_url)
                        if len(self._wechat_short) > 256:
                            self._wechat_short.popitem(last=False)
                return article
        except httpx.HTTPError:
            raise ApiError(502, "页面请求失败", "NETWORK_ERROR", "resolve") from None
        return None

    async def fetch_bytes(self, url: str) -> tuple[bytes, str]:
        host = urlsplit(url).netloc
        if host == "pbs.twimg.com":
            referer = "https://x.com/"
            proxy = self.settings.x_media_proxy
        elif host in wechat.CDNS:
            referer = wechat.SITE + "/"
            proxy = None
        else:
            raise ApiError(400, "不支持的图片来源", "UNSUPPORTED_URL", "download")
        try:
            response = await self.get(url, proxy=proxy, Referer=referer)
            response.raise_for_status()
        except httpx.HTTPError:
            raise ApiError(502, "图片下载失败", "NETWORK_ERROR", "download") from None
        mime = response.headers.get("content-type", "").lower()
        if not mime.startswith("image/") or not response.content:
            raise ApiError(502, "图片内容无效", "INVALID_IMAGE", "download")
        return response.content, mime

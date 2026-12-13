"""Single public WeChat articles. Only the content subtree becomes Markdown."""

import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import parse_qs, urlencode

import httpx
from lxml import html

from brew.api.schemas import WechatArticle
from brew.errors import ApiError

SITE = "https://mp.weixin.qq.com"
KEYS = ("__biz", "mid", "idx", "sn")
CDNS = {"mmbiz.qpic.cn", "mmbiz.qlogo.cn", "mmbiz.qpic.com"}


def article_url(parts) -> str:
    if re.fullmatch(r"/s/[\w-]+/?", parts.path, re.ASCII):
        return SITE + parts.path.rstrip("/")
    params = parse_qs(parts.query)
    if parts.path == "/s" and all(params.get(k) for k in KEYS):
        return SITE + "/s?" + urlencode({k: params[k][0] for k in KEYS})
    raise ApiError(400, "仅支持单篇公众号文章", "UNSUPPORTED_URL", "resolve")


def _markdown(node, images: list[str]) -> str:
    tag = node.tag
    if not isinstance(tag, str) or tag in {"script", "style", "noscript"}:
        return ""
    if tag == "br":
        return "\n"
    if tag in {"video", "iframe", "mpvideo", "mp-video", "embed"}:
        return "\n\n[嵌入视频]\n\n"
    if tag in {"audio", "mpvoice", "mp-common-mpaudio", "qqmusic"}:
        return "\n\n[嵌入音频]\n\n"
    if tag == "img":
        src = (node.get("data-src") or node.get("src") or "").strip()
        if src.startswith("//"):
            src = "https:" + src
        if re.match(r"^https?://(?:mmbiz\.qpic\.cn|mmbiz\.qlogo\.cn|mmbiz\.qpic\.com)/", src):
            url = "https://" + src.split("://", 1)[1]
            images.append(url)
            return f"\n\n![]({url})\n\n"
        return ""

    body = node.text or ""
    for child in node:
        body += _markdown(child, images) + (child.tail or "")
    if tag in {"p", "section", "div", "article", "ul", "ol", "blockquote"}:
        body = body.strip()
        if tag == "blockquote":
            body = "\n".join("> " + line for line in body.splitlines())
        return f"\n\n{body}\n\n"
    if re.fullmatch("h[1-6]", tag):
        return "\n\n" + "#" * int(tag[1]) + " " + body.strip() + "\n\n"
    if tag == "li":
        parent = node.getparent()
        prefix = f"{parent.index(node) + 1}. " if parent.tag == "ol" else "- "
        return prefix + body.strip() + "\n"
    if tag == "a" and node.get("href", "").startswith(("https://", "http://")):
        return f"[{body}]({node.get('href')})"
    return body


def parse(response: httpx.Response) -> WechatArticle:
    source = response.content.decode("utf-8", "replace")
    doc = html.fromstring(source.strip() or "<html/>")
    content = doc.get_element_by_id("js_content", None)
    images = []
    text = _markdown(content, images).strip() if content is not None else ""
    if not text:
        visible = " ".join(doc.xpath("//text()[not(parent::script or parent::style)]"))
        if response.status_code in (403, 429) or re.search("环境异常|完成验证|访问过于频繁|验证码", visible):
            raise ApiError(503, "公众号需要验证", "WECHAT_VERIFICATION", "resolve")
        if re.search("违规|违反|被屏蔽|停止访问|无法查看", visible):
            raise ApiError(403, "文章被屏蔽", "WECHAT_BLOCKED", "resolve")
        if response.status_code in (404, 410) or re.search("已.{0,8}删除|文章不存在", visible):
            raise ApiError(404, "文章已删除", "WECHAT_DELETED", "resolve")
        raise ApiError(502, "未找到文章正文", "WECHAT_PARSE_FAILED", "resolve")

    scripts = "\n".join(doc.xpath("//script/text()"))

    def variable(name):
        match = re.search(
            rf"""\b{name}\s*=\s*(?:["']{{2}}\s*\|\|\s*)?["']?([^"';\s|]+)""", scripts
        )
        return unescape(match[1]).replace(r"\x3d", "=") if match else ""

    def field(key):
        element = doc.get_element_by_id(key, None)
        if element is not None and element.text_content().strip():
            return element.text_content().strip()
        values = doc.xpath("//meta[@property=$key or @name=$key]/@content", key=key)
        return values[0].strip() if values else ""

    params = {k: variable(k.lstrip("_")) or variable(k) for k in KEYS}
    canonical = str(response.url)
    if all(params.values()):
        canonical = SITE + "/s?" + urlencode(params)
    published = field("publish_time") or field("article:published_time") or variable("publish_time")
    epoch = variable("ct") or variable("create_time") or published
    if re.fullmatch(r"\d{10}", epoch):
        published = datetime.fromtimestamp(int(epoch), timezone.utc).isoformat()
    return WechatArticle(
        canonical_url=canonical,
        title=field("activity-name") or field("og:title") or variable("msg_title"),
        account=field("js_name") or variable("nickname") or field("og:site_name"),
        author=field("js_author_name") or field("author") or field("og:article:author") or variable("author") or None,
        published_at=published or None,
        text=re.sub(r"\n\s*\n", "\n\n", text),
        images=images,
    )

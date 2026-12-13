"""Normalize FxTwitter and public embed responses into a single X post."""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

import httpx

from brew.api.schemas import XPost, XQuote
from brew.errors import ApiError

HOSTS = {"x.com", "twitter.com", "mobile.twitter.com", "www.x.com", "www.twitter.com"}
EMBED = "https://cdn.syndication.twimg.com/tweet-result"
ARTICLE_LINK = re.compile(r"https?://(?:www\.)?(?:twitter|x)\.com/i/article/")
HEADINGS = {
    "one": "#",
    "two": "##",
    "three": "###",
    "four": "####",
    "five": "#####",
    "six": "######",
}


def _original(src: str) -> str:
    parts = urlsplit(src)
    if parts.netloc != "pbs.twimg.com" or parts.scheme not in {"https", "http"}:
        raise ValueError("unexpected image source")
    params = dict(parse_qsl(parts.query))
    params["name"] = "orig"
    return "https://pbs.twimg.com" + parts.path + "?" + urlencode(params)


def _mp4(videos) -> str | None:
    choices = []
    for video in videos:
        info = video.get("video_info") or video
        for item in [*info.get("variants", []), video]:
            url = item.get("url", "")
            if not url.startswith("https://video.twimg.com/"):
                continue
            if item.get("content_type") == "video/mp4" or urlsplit(url).path.endswith(
                ".mp4"
            ):
                choices.append(
                    (int(item.get("bitrate") or item.get("bit_rate") or 0), url)
                )
    if videos and not choices:
        raise ValueError("no playable variant")
    return max(choices)[1] if choices else None


def _text(post):
    text = post["text"]
    entities = post.get("entities") or {}
    facets = (post.get("raw_text") or {}).get("facets", [])
    for item in [*entities.get("urls", []), *entities.get("media", []), *facets]:
        short = item.get("url") or item.get("original")
        expanded = item.get("expanded_url") or item.get("replacement")
        if item.get("type") == "media" or "media_url_https" in item:
            expanded = ""
        if short and expanded is not None:
            text = text.replace(short, expanded)
    return text.strip()


def _author(post):
    user = post.get("author") or post["user"]
    return {"author": user["name"], "username": user["screen_name"]}


def _article(article, images, videos):
    content = article["content"]
    entities = content.get("entityMap", {})
    if isinstance(entities, list):
        entities = {str(e["key"]): e["value"] for e in entities}
    media = {
        str(m["media_id"]): m["media_info"] for m in article.get("media_entities", [])
    }
    if not content["blocks"]:
        raise ValueError("empty article")
    lines = ["# " + article["title"]]
    ordered = 0
    for block in content["blocks"]:
        kind = block["type"]
        body = block.get("text", "").strip()
        ordered = ordered + 1 if kind == "ordered-list-item" else 0
        if kind == "atomic":
            for span in block["entityRanges"]:
                entity = entities[str(span["key"])]
                data = entity["data"]
                if entity["type"] != "MEDIA":
                    lines.append(data.get("markdown") or data.get("url") or body)
                    continue
                for item in data["mediaItems"]:
                    info = media[str(item["mediaId"])]
                    if info.get("variants") or info.get("video_info"):
                        videos.append(info)
                        lines.append("[嵌入视频]")
                    else:
                        image = _original(info.get("original_img_url") or info["url"])
                        images.append(image)
                        caption = item.get("caption") or data.get("caption") or ""
                        lines.append(f"![{caption}]({image})")
            continue
        if kind.startswith("header-"):
            body = HEADINGS.get(kind[7:], "##") + " " + body
        elif kind == "unordered-list-item":
            body = "- " + body
        elif ordered:
            body = f"{ordered}. {body}"
        elif kind == "blockquote":
            body = "> " + body.replace("\n", "\n> ")
        if body:
            lines.append(body)
    return "\n\n".join(lines)


def _published(post):
    if post.get("created_timestamp"):
        return datetime.fromtimestamp(int(post["created_timestamp"]), UTC).isoformat()
    stamp = post.get("created_at")
    if stamp and not stamp[0].isdigit():
        return parsedate_to_datetime(stamp).isoformat()
    return stamp


def parse(post: dict, canonical: str) -> XPost:
    images, videos = [], []
    article = post.get("article")
    if article:
        text = _article(article, images, videos)
        kind = "article"
    else:
        text = _text(post)
        if ARTICLE_LINK.search(text) or (post.get("article") is not None):
            raise ApiError(
                502, "无法获取 X 长文正文", "X_ARTICLE_UNAVAILABLE", "resolve"
            )
        kind = "post"
        media = post.get("media") or {}
        images.extend(_original(photo["url"]) for photo in media.get("photos", []))
        videos.extend(media.get("videos", []))
        for item in post.get("mediaDetails", []):
            if item["type"] == "photo":
                images.append(_original(item["media_url_https"]))
            elif item["type"] in {"video", "animated_gif"}:
                videos.append(item)
            if item.get("url"):
                text = text.replace(item["url"], "").strip()
        if videos:
            text = (text + "\n\n[嵌入视频]").strip()
        if not text and not images:
            raise ValueError("empty post")

    quote = post.get("quote") or post.get("quoted_tweet")
    return XPost(
        **_author(post),
        canonical_url=canonical,
        kind=("mixed" if images else "video") if videos else kind,
        text=text,
        title=article["title"] if article else None,
        images=images,
        video_url=_mp4(videos),
        published_at=_published(post),
        quote=XQuote(**_author(quote), text=_text(quote))
        if quote and "text" in quote
        else None,
        counts={
            "liked": post.get("likes", post.get("favorite_count")),
            "shared": post.get("retweets", post.get("retweet_count")),
            "commented": post.get(
                "replies", post.get("reply_count", post.get("conversation_count"))
            ),
            "views": post.get("views"),
        },
    )


def _payload(response, embed):
    try:
        data = response.json()
    except ValueError:
        data = {}
    status = response.status_code
    if not isinstance(data, dict):
        data = {}
    if status == 200 and not embed:
        status = int(data.get("code", 200))
    message = str(data.get("message", "")).lower()
    if status == 429:
        raise ApiError(429, "X 请求过于频繁", "X_RATE_LIMITED", "resolve")
    if status >= 500:
        raise ValueError("upstream failure")
    if "suspend" in message:
        raise ApiError(403, "账号已停用", "X_SUSPENDED", "resolve")
    if status in {401, 403} or "protected" in message or "private" in message:
        raise ApiError(403, "帖子受保护", "X_PROTECTED", "resolve")
    if status in {404, 410} or (
        embed and status == 200 and data == {} and response.content.strip() == b"{}"
    ):
        raise ApiError(404, "帖子不存在或已删除", "X_DELETED", "resolve")
    if status != 200:
        raise ValueError("unexpected response")
    return data if embed else data["tweet"]


async def resolve(path, settings, limiter, get) -> XPost:
    match = re.fullmatch(r"/([A-Za-z0-9_]{1,15})/status/([0-9]+)/?", path)
    if not match:
        raise ApiError(400, "仅支持单条 X 帖子", "UNSUPPORTED_URL", "resolve")
    permalink = f"/{match[1]}/status/{match[2]}"
    canonical = "https://x.com" + permalink
    primary = settings.x_api_base.rstrip("/") + permalink
    headers = {"Host": settings.x_api_host} if settings.x_api_host else {}
    article_seen = False
    for embed, url in [(False, primary), (True, f"{EMBED}?id={match[2]}&token=brew")]:
        await limiter.wait()
        try:
            response = await get(url, **({} if embed else headers))
            post = _payload(response, embed)
            if not embed:
                article_seen = post.get("article") is not None
            return parse(post, canonical)
        except (
            httpx.HTTPError,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
            IndexError,
            OverflowError,
            OSError,
        ):
            if article_seen:
                break
            # Only one fallback, and never substitute a teaser for an article.
            continue
    if article_seen:
        raise ApiError(502, "无法获取 X 长文正文", "X_ARTICLE_UNAVAILABLE", "resolve")
    raise ApiError(502, "两个接口均无法获取帖子", "X_UNAVAILABLE", "resolve")

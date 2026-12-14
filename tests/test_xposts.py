import asyncio
from dataclasses import replace

import httpx
import pytest
from helpers import AUTH, wait_terminal

URL = "https://x.com/example/status/123"
AUTHOR = {"name": "示例", "screen_name": "example"}
PHOTO = "https://pbs.twimg.com/media/example.jpg"
VIDEO = "https://video.twimg.com/example.mp4"
VARIANTS = [
    {
        "content_type": "application/x-mpegURL",
        "url": "https://video.twimg.com/list.m3u8",
    },
    {"content_type": "video/mp4", "bitrate": 800, "url": VIDEO},
    {"content_type": "video/mp4", "bitrate": 100, "url": VIDEO + "?small"},
]
POST = {"author": AUTHOR, "text": "文字", "created_timestamp": 1700000000}
EMBED = {
    "user": AUTHOR,
    "text": "备用 https://t.co/a",
    "entities": {
        "urls": [{"url": "https://t.co/a", "expanded_url": "https://example.org/"}],
    },
}


def resolve(client, url=URL):
    return client.post("/v1/resolve", headers=AUTH, json={"url": url})


def test_plain_and_quote(start, settings):
    def handle(req):
        assert str(req.url) == "https://example.org/api/example/status/123"
        assert req.headers["host"] == "fxtwitter.com"
        return httpx.Response(
            200,
            json={
                "tweet": {
                    **POST,
                    "text": "文字 https://t.co/a",
                    "likes": 9,
                    "views": 0,
                    "raw_text": {
                        "facets": [
                            {
                                "type": "url",
                                "original": "https://t.co/a",
                                "replacement": "https://example.org/",
                            }
                        ]
                    },
                    "quote": {**POST, "text": "引用"},
                }
            },
        )

    config = replace(
        settings, x_api_base="https://example.org/api/", x_api_host="fxtwitter.com"
    )
    with start(
        app_settings=config, link_transport=httpx.MockTransport(handle)
    ) as client:
        data = resolve(
            client, "https://mobile.twitter.com/example/status/123?s=1"
        ).json()
    assert data["kind"] == "post" and data["platform"] == "x"
    assert data["canonical_url"] == URL and data["text"] == "文字 https://example.org/"
    assert data["video_url"] is None and data["images"] == []
    assert data["quote"]["text"] == "引用" and data["quote"]["username"] == "example"
    assert data["counts"]["liked"] == 9 and data["counts"]["views"] == 0
    assert data["published_at"] == "2023-11-14T22:13:20+00:00"


def test_article(start):
    article = {
        "title": "示例长文",
        "content": {
            "blocks": [
                {"type": "header-two", "text": "小节"},
                {"type": "unstyled", "text": "一段"},
                {"type": "atomic", "entityRanges": [{"key": 0}]},
                {"type": "ordered-list-item", "text": "一项"},
                {"type": "blockquote", "text": "引用"},
                {"type": "atomic", "entityRanges": [{"key": 1}]},
            ],
            "entityMap": [
                {
                    "key": str(i),
                    "value": {
                        "type": "MEDIA",
                        "data": {
                            "caption": "图注",
                            "mediaItems": [{"mediaId": str(i)}],
                        },
                    },
                }
                for i in [0, 1]
            ],
        },
        "media_entities": [
            {"media_id": str(i), "media_info": {"original_img_url": PHOTO + str(i)}}
            for i in [1, 0]
        ],
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={"tweet": {**POST, "article": article}},
        )
    )
    with start(link_transport=transport) as client:
        data = resolve(client).json()
    assert data["kind"] == "article" and data["video_url"] is None
    assert data["images"] == [PHOTO + "0?name=orig", PHOTO + "1?name=orig"]
    assert data["text"].split("\n\n") == [
        "# 示例长文",
        "## 小节",
        "一段",
        f"![图注]({PHOTO}0?name=orig)",
        "1. 一项",
        "> 引用",
        f"![图注]({PHOTO}1?name=orig)",
    ]


@pytest.mark.parametrize("video", [False, True])
def test_collect(start, fake_model, video):
    def handle(req):
        if req.url.host == "api.fxtwitter.com":
            return httpx.Response(
                200,
                json={
                    "tweet": {
                        **POST,
                        "media": {
                            "photos": [{"url": PHOTO + "?name=small"}],
                            "videos": [{"variants": VARIANTS}] if video else [],
                        },
                    }
                },
            )
        assert str(req.url) == PHOTO + "?name=orig"
        return httpx.Response(
            200, content=b"image", headers={"Content-Type": "image/jpeg"}
        )

    with start(link_transport=httpx.MockTransport(handle)) as client:
        job = client.post(
            "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": URL}
        ).json()
        assert wait_terminal(client, job["id"])["status"] == "succeeded"
        data = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()["result"]
        assert data["kind"] == ("mixed" if video else "post")
        assert data["video_url"] == (VIDEO if video else None)
        assert [f["filename"] for f in data["files"]] == ["01.jpg"]
        fake_model.vision_replies = ['{"text":"字","description":"图"}']
        read = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={
                "kind": "read_images",
                "source_job_id": job["id"],
            },
        ).json()
        assert wait_terminal(client, read["id"])["status"] == "succeeded"


@pytest.mark.parametrize("failure", ["network", "server", "schema"])
@pytest.mark.parametrize("kind", ["article", "video", "post"])
def test_embed_fallback(start, settings, failure, kind):
    calls = []

    def handle(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            if failure == "network":
                raise httpx.ConnectError("offline")
            return httpx.Response(
                503 if failure == "server" else 200, json={"tweet": {}}
            )
        assert req.headers["host"] == "cdn.syndication.twimg.com"
        assert req.url.params["id"] == "123"
        if kind == "article":
            return httpx.Response(
                200, json={**EMBED, "text": "https://x.com/i/article/456"}
            )
        if kind == "video":
            return httpx.Response(
                200,
                json={
                    **EMBED,
                    "mediaDetails": [
                        {"type": "animated_gif", "video_info": {"variants": VARIANTS}},
                    ],
                },
            )
        return httpx.Response(
            200,
            json={
                **EMBED,
                "mediaDetails": [
                    {"type": "photo", "media_url_https": PHOTO},
                ],
            },
        )

    config = replace(settings, x_min_interval=0, x_api_host="fxtwitter.com")
    with start(
        app_settings=config, link_transport=httpx.MockTransport(handle)
    ) as client:
        data = resolve(client, URL.replace("x.com", "twitter.com")).json()
    assert calls == ["api.fxtwitter.com", "cdn.syndication.twimg.com"]
    if kind == "article":
        assert data["error_code"] == "X_ARTICLE_UNAVAILABLE"
    elif kind == "video":
        assert data["kind"] == "video" and data["video_url"] == VIDEO
    else:
        assert data["text"] == "备用 https://example.org/"
        assert data["images"] == [PHOTO + "?name=orig"]


@pytest.mark.parametrize(
    "status,message,code",
    [
        (404, "", "X_DELETED"),
        (403, "protected", "X_PROTECTED"),
        (403, "suspended", "X_SUSPENDED"),
        (429, "", "X_RATE_LIMITED"),
    ],
)
def test_errors(start, status, message, code):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(status, json={"message": message})
    )
    with start(link_transport=transport) as client:
        job = client.post(
            "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": URL}
        ).json()
        done = wait_terminal(client, job["id"])
        assert done["error_code"] == code and done["retryable"] == (status == 429)


@pytest.mark.parametrize("path", ["/example", "/search?q=abc", "/i/lists/1"])
def test_unsupported(start, path):
    with start() as client:
        assert (
            resolve(client, "https://x.com" + path).json()["error_code"]
            == "UNSUPPORTED_URL"
        )


def test_shared_intervals_and_config(monkeypatch):
    from brew.config import Settings
    from brew.links import GraphicLinks

    for name in ("BREW_ROOT", "BREW_SETTINGS_FILE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {
        "BREW_API_TOKEN": "test",
        "BREW_OPENCODE_API_KEY": "test",
        "BREW_DATA_DIR": "data",
        "BREW_X_API_BASE": "https://example.org",
        "BREW_X_API_HOST": "fxtwitter.com",
        "BREW_X_MIN_INTERVAL": "2.5",
        "BREW_WECHAT_MIN_INTERVAL": "8",
    }.items():
        monkeypatch.setenv(name, value)
    settings = Settings.from_env()
    links = GraphicLinks(settings)
    assert settings.x_api_base == "https://example.org"
    assert settings.x_api_host == "fxtwitter.com"
    assert links.x.min_interval == 2.5 and links.wechat.min_interval == 8


def test_malformed_article_never_returns_teaser(start):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, json={"tweet": {**POST, "article": {"title": "示例长文"}}}
        )
    )
    with start(link_transport=transport) as client:
        assert resolve(client).json()["error_code"] == "X_ARTICLE_UNAVAILABLE"


def test_both_sources_fail(start, settings):
    transport = httpx.MockTransport(lambda req: httpx.Response(503))
    with start(
        app_settings=replace(settings, x_min_interval=0), link_transport=transport
    ) as client:
        assert resolve(client).json()["error_code"] == "X_UNAVAILABLE"


def test_proxy_only_for_x_images(settings, monkeypatch):
    from brew.links import GraphicLinks

    proxy = "http://proxy.example:8080"
    links = GraphicLinks(replace(settings, x_media_proxy=proxy))
    routes = []
    original = httpx.AsyncClient

    def client(**kwargs):
        routes.append(kwargs.pop("proxy", None))
        kwargs["transport"] = httpx.MockTransport(
            lambda req: httpx.Response(
                200, content=b"image", headers={"Content-Type": "image/jpeg"}
            )
        )
        return original(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    asyncio.run(links.get("https://api.fxtwitter.com/example/status/123"))
    asyncio.run(links.fetch_bytes(PHOTO))
    asyncio.run(links.fetch_bytes("https://mmbiz.qpic.cn/example"))
    assert routes == [None, proxy, None]

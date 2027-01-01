"""Exercise the entire job with isolated search, DNS, document and model fakes."""

import asyncio
import io
import json
import sqlite3
import threading
from dataclasses import replace
from ipaddress import IPv4Network

import httpx
import pytest
from PIL import Image
from helpers import AUTH, wait_terminal

from brew import sources
from brew.config import Settings

KEY = "test-search-secret"
PLAN = {"topic": "海洋", "queries": ["海水", "冰", "ocean"]}
DRAFT = {
    "title": "冰下的海洋",
    "markdown": "甲[3]乙[1]丙[3][80][0]\n## 参考文献\n[2] 编造",
    "references": [{"url": "https://invalid.example/"}],
}
PUBLIC = "93.184.216.34"


def test_page_images_keep_context():
    markup = """<title>冰</title><meta property="og:image" content="/cover">
    <article><p>附近文字</p><figure><img src="ice" width="640" height="300" alt="浮冰">
    <figcaption>海冰</figcaption></figure><img src="/small" width="32">
    <img src="/avatar.jpg"><img src="/placeholder.png"><img class="icon" src="/other"></article>"""
    transport = httpx.MockTransport(lambda req: httpx.Response(200, html=markup))
    source, = asyncio.run(sources.fetch_sources(["https://source.test/a"], transport))
    photo, cover = source.images
    assert photo.url == "https://source.test/ice"
    assert (photo.alt, photo.caption, photo.width, photo.height) == ("浮冰", "海冰", 640, 300)
    assert "附近文字" in photo.nearby
    assert cover.url == "https://source.test/cover"


@pytest.mark.parametrize("attribute", ["srcset", "data-srcset"])
def test_srcset_prefers_largest_bounded_width(attribute):
    markup = f"""<title>冰</title><article>海冰
    <img width="224" height="126" src="/thumb" {attribute}="/plain,
        /resize,fit/ice?a=2,3 2000w, /huge 2001w, /mid 960w, /density 3x">
    <img src="/other" {attribute}="/wide 1200w">
    <img data-src="/lazy" src="/small" {attribute}="/huge 2400w, /double 2x">
    </article>"""
    transport = httpx.MockTransport(lambda req: httpx.Response(200, html=markup))
    source, = asyncio.run(sources.fetch_sources(["https://source.test/a"], transport))
    photo, other, lazy = source.images
    assert photo.url == "https://source.test/resize,fit/ice?a=2,3"
    assert (photo.width, photo.height) == (2000, 1125)
    assert (other.url, other.width, other.height) == ("https://source.test/wide", 1200, None)
    assert lazy.url == "https://source.test/lazy"


def png(color="blue"):
    stream = io.BytesIO()
    Image.new("RGB", (640, 360), color).save(stream, "PNG")
    return stream.getvalue()


def test_safe_image_download():
    seen = []

    def serve(req):
        seen.append(req.url.path)
        assert req.url.host == PUBLIC
        assert "authorization" not in req.headers and "cookie" not in req.headers
        if req.url.path == "/bounce":
            return httpx.Response(302, headers={"Location": "http://localhost/"})
        mime = "image/jpeg" if req.url.path == "/wrong" else "image/png"
        data = {"/svg": b"<svg/>", "/fake": b"<html>", "/large": b"x" * 8388609}
        return httpx.Response(200, content=data.get(req.url.path, png()), headers={"Content-Type": mime})

    def fetch(path):
        return asyncio.run(sources.fetch_image("https://source.test/" + path, httpx.MockTransport(serve)))

    assert fetch("ok") == (png(), "image/png")
    for path in ("bounce", "svg", "fake", "wrong", "large"):
        with pytest.raises((ValueError, OSError)):
            fetch(path)
    assert len(seen) == 6


def test_animated_pixel_limit(monkeypatch):
    monkeypatch.setattr(sources, "IMAGE_PIXELS", 100000)
    stream = io.BytesIO()
    Image.new("RGB", (300, 200)).save(stream, "GIF", save_all=True,
                                     append_images=[Image.new("RGB", (300, 200), "red")])
    with pytest.raises(ValueError):
        sources.validate_image(stream.getvalue(), "image/gif")


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch):
    async def answers(self, host, port, **kwargs):
        addresses = {
            "mixed.test": [PUBLIC, "127.0.0.1"],
            "source.test": [PUBLIC],
            "bounce.test": [PUBLIC],
        }.get(host, [host])
        return [(None, None, None, "", (ip, port)) for ip in addresses]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", answers)


def page(number):
    return httpx.Response(
        200,
        html=f"""
        <head><title>文档{number}</title><meta property="og:site_name" content="样例站">
        <meta name="author" content="作者"><meta property="article:published_time" content="2025-01-01"></head>
        <article><nav>导航</nav><p>资料{number}</p><div class="ads">广告</div>
        <script>不可见</script>{"文" * 6500}</article>
    """,
    )


class Offline:
    def __init__(self):
        self.replies = [PLAN, DRAFT]
        self.calls = []
        self.searches = []
        self.pages = []
        self.status = 200
        self.count = 3

    def model(self, request):
        assert KEY not in request.headers["authorization"]
        payload = json.loads(request.content)
        message = payload["messages"][-1]["content"]
        if message == "ping":
            return httpx.Response(200, json={})
        self.calls.append(json.loads(message))
        reply = self.replies.pop(0)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps(reply)}}]}
        )

    def search(self, request):
        assert request.headers["authorization"] == "Bearer " + KEY
        assert str(request.url) == "https://api.tavily.com/search"
        data = json.loads(request.content)
        assert data["max_results"] == 5 and data["search_depth"] == "basic"
        self.searches.append(data["query"])
        if not self.status:
            raise httpx.ConnectError(KEY)
        if self.status != 200:
            return httpx.Response(self.status, text=KEY)
        results = [
            {
                "url": f"https://source.test/{n}#part",
                "title": "搜索标题",
                "content": "搜索片段",
            }
            for n in range(1, self.count + 1)
        ]
        return httpx.Response(200, json={"results": results})

    def web(self, request):
        assert request.url.host == PUBLIC
        assert (
            request.headers["host"]
            == request.extensions["sni_hostname"]
            == "source.test"
        )
        assert (
            "authorization" not in request.headers and "cookie" not in request.headers
        )
        self.pages.append(request.url.path)
        return page(request.url.path[1:])

    def app(self, start, settings):
        return start(
            app_settings=replace(settings, search_api_key=KEY),
            transport=httpx.MockTransport(self.model),
            search_transport=httpx.MockTransport(self.search),
            page_transport=httpx.MockTransport(self.web),
        )


def submit(client, **options):
    resp = client.post("/v1/jobs", headers=AUTH, json={"kind": "essay", **options})
    assert resp.status_code == 201
    return wait_terminal(client, resp.json()["id"])


def test_illustrated_essay(start, settings):
    fake = Offline()
    fake.replies[1] = {
        **DRAFT, "markdown": "甲[3]\n\n![](image:1)![](image:2)![](image:3)![](image:4)\n\n乙[1]![](image:99)",
        "images": [{"id": 2}, {"id": 1, "caption": "**海冰**[1]\nhttps://example.org"},
                   {"id": 1}, {"id": 3, "caption": "浮冰"}, {"id": 99}, {"id": []}],
    }

    def web(req):
        path = req.url.path
        if path.startswith("/photo"):
            fake.pages.append(path)
            return httpx.Response(200, content=png("red" if path == "/photo1" else "blue"),
                                  headers={"Content-Type": "image/png"})
        return httpx.Response(200, html=f'<title>冰</title><article>冰<img src="/photo{path[1:]}" alt="冰"></article>')

    fake.web = web
    with fake.app(start, settings) as client:
        job = submit(client)
        path = "/v1/jobs/" + job["id"]
        result = client.get(path + "/result", headers=AUTH).json()["result"]
        assert result["markdown"] == "![](image:1)\n\n甲[1]\n\n![](image:2)\n\n乙[2]"
        assert sorted(fake.pages) == ["/photo1", "/photo3"]
        assert fake.calls[1]["sources"][0]["images"][0]["alt"] == "冰"
        assert [i["reference"] for i in result["images"]] == [2, 1]
        assert result["images"][0]["caption"] == "海冰"
        assert client.get(path + "/files", headers=AUTH).json()["items"] == result["files"]
        for file, photo in zip(result["files"], result["images"], strict=True):
            assert file["id"] == photo["file_id"]
            assert client.get(file["download_url"], headers=AUTH).content == png(
                "red" if photo["reference"] == 2 else "blue")
        assert client.delete(path, headers=AUTH).status_code == 204
        assert not (settings.data_dir / "jobs" / job["id"]).exists()


@pytest.mark.parametrize("selection,markers", [
    ([], "![](image:1)"),
    ([{"id": 1}], ""),
    ([{"id": 1}], "![](image:1)![](image:1)"),
    ([{"id": 99}], "![](image:1)"),
    (None, "![](image:1)"),
])
def test_declined_photos_are_not_downloaded(start, settings, selection, markers):
    fake = Offline()
    fake.replies[1] = {**DRAFT, "images": selection, "markdown": markers + "冰[1]"}

    def web(req):
        fake.pages.append(req.url.path)
        return httpx.Response(200, html='<title>冰</title><article>冰<img src="/unrelated"></article>')

    fake.web = web
    with fake.app(start, settings) as client:
        job = submit(client)
        assert job["status"] == "succeeded"
        result = client.get("/v1/jobs/" + job["id"] + "/result", headers=AUTH).json()["result"]
        assert result["images"] == result["files"] == []
        assert result["markdown"] == "冰[1]"
    assert len(fake.calls) == 2
    assert sorted(fake.pages) == ["/1", "/2", "/3"]


@pytest.mark.parametrize("failure", ["http", "invalid", "all"])
def test_srcset_fallback_shares_download_budget(start, settings, failure):
    fake = Offline()
    fake.replies[1] = {
        **DRAFT, "images": [{"id": n} for n in range(1, 6)],
        "markdown": "海冰[1]" + "".join(f"![](image:{n})" for n in range(1, 6)),
    }

    def web(req):
        path = req.url.path
        if path.startswith(("/big", "/thumb")):
            fake.pages.append(path)
            if failure == "all" or (path.startswith("/big") and failure == "http"):
                return httpx.Response(503)
            data = b"<svg/>" if path.startswith("/big") else png()
            return httpx.Response(200, content=data, headers={"Content-Type": "image/png"})
        tags = "".join(
            f'<img width="224" height="126" src="/thumb{n}" srcset="/big{n} 1280w">'
            for n in range(1, 6 if failure == "all" else 2)
        )
        # The fallback may also be offered separately as the page cover.
        cover = '<meta property="og:image" content="/thumb1">'
        return httpx.Response(200, html=f"<title>冰</title>{cover}<article>冰{tags}</article>")

    fake.web = web
    with fake.app(start, settings) as client:
        job = submit(client)
        result = client.get("/v1/jobs/" + job["id"] + "/result", headers=AUTH).json()["result"]
        assert fake.pages[:2] == ["/big1", "/thumb1"]
        info = fake.calls[1]["sources"][0]["images"][0]
        assert (info["width"], info["height"]) == (1280, 720)
        assert "/thumb" not in str(info)
        if failure == "all":
            assert len(fake.pages) == 8
            assert result["images"] == result["files"] == []
        else:
            assert len(fake.pages) == 2
            file, = result["files"]
            assert client.get(file["download_url"], headers=AUTH).content == png()


def test_failed_downloads_leave_only_text(start, settings):
    fake = Offline()
    fake.replies[1] = {
        **DRAFT, "images": [{"id": 1}, {"id": 2}],
        "markdown": "![](image:1)\n\n冰[1]\n\n![](image:2)\n\n![](https://example.org/raw)",
    }

    def web(req):
        if req.url.path == "/broken":
            return httpx.Response(503)
        if req.url.path == "/fake":
            return httpx.Response(200, content=b"<svg/>", headers={"Content-Type": "image/png"})
        return httpx.Response(200, html='<title>冰</title><article>冰<img src="/broken"><img src="/fake"></article>')

    fake.web = web
    with fake.app(start, settings) as client:
        job = submit(client)
        assert job["status"] == "succeeded"
        path = "/v1/jobs/" + job["id"]
        result = client.get(path + "/result", headers=AUTH).json()["result"]
        assert result["markdown"] == "冰[1]"
        assert result["images"] == result["files"] == []
        assert client.get(path + "/files", headers=AUTH).json()["total"] == 0
        assert not (settings.data_dir / "jobs" / job["id"]).exists()


def test_failed_file_registration_keeps_other_image(start, settings, monkeypatch):
    from brew.store import FileStore

    insert = FileStore.insert

    def fail_first(connection, record):
        if record.filename == "01.png":
            raise sqlite3.IntegrityError("file unavailable")
        insert(connection, record)

    monkeypatch.setattr(FileStore, "insert", staticmethod(fail_first))
    fake = Offline()
    fake.replies[1] = {**DRAFT, "images": [{"id": 1}, {"id": 2}],
                       "markdown": "![](image:1)![](image:2)" + DRAFT["markdown"]}

    def web(req):
        if req.url.path.startswith("/photo"):
            return httpx.Response(200, content=png("red" if req.url.path == "/photo1" else "blue"),
                                  headers={"Content-Type": "image/png"})
        return httpx.Response(200, html='<title>冰</title><article>冰<img src="/photo1"><img src="/photo2"></article>')

    fake.web = web
    with fake.app(start, settings) as client:
        job = submit(client)
        assert job["status"] == "succeeded"
        path = "/v1/jobs/" + job["id"]
        result = client.get(path + "/result", headers=AUTH).json()["result"]
        assert result["markdown"] == "![](image:1)\n\n甲[1]乙[2]丙[1]"
        assert len(result["images"]) == len(result["files"]) == 1
        folder = settings.data_dir / "jobs" / job["id"]
        assert [p.name for p in folder.iterdir()] == ["02.png"]


@pytest.mark.parametrize("guided", [False, True])
def test_essay(start, settings, guided, caplog):
    fake = Offline()
    args = {}
    if guided:
        args = {"prompt": "关于海洋", "avoid_titles": ["旧作"]}
        fake.replies.insert(1, {**DRAFT, "title": " 旧作 "})
    with fake.app(start, settings) as client:
        health = client.get("/v1/health", headers=AUTH)
        assert health.json()["search"] == {"configured": True, "provider": "tavily"}
        assert not fake.searches
        job = submit(client, **args)
        assert job["status"] == "succeeded", job
        path = "/v1/jobs/" + job["id"]
        response = client.get(path + "/result", headers=AUTH)
        assert KEY not in response.text + health.text + caplog.text
        data = response.json()
        result = data["result"]
        assert data["kind"] == result["kind"] == "essay"
        assert result["markdown"] == "甲[1]乙[2]丙[1]"
        assert result["title"] == DRAFT["title"]
        refs = result["references"]
        assert [(r["n"], r["title"], r["url"]) for r in refs] == [
            (1, "文档3", "https://source.test/3"),
            (2, "文档1", "https://source.test/1"),
        ]
        for r in refs:
            assert r["site"] == "样例站" and r["author"] == "作者"
            assert r["published_at"] == "2025-01-01" and r["accessed_at"]
            assert "text" not in r
        assert fake.searches == PLAN["queries"]
        assert sorted(fake.pages) == ["/1", "/2", "/3"]
        assert (
            fake.calls[0]["prompt"]
            == fake.calls[-1]["prompt"]
            == args.get("prompt", "")
        )
        assert fake.calls[-1]["avoid_titles"] == args.get("avoid_titles", [])
        assert fake.calls[-1]["topic"] == PLAN["topic"]
        for s in fake.calls[-1]["sources"]:
            assert len(s["text"]) == 6000
            assert all(
                t not in s["text"] for t in ("广告", "导航", "不可见", "搜索片段")
            )
        assert client.get("/v1/jobs?kind=essay", headers=AUTH).json()["total"] == 1
        assert client.delete(path, headers=AUTH).status_code == 204


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "SEARCH_UNAUTHORIZED"),
        (429, "SEARCH_RATE_LIMITED"),
        (503, "SEARCH_UNREACHABLE"),
        (0, "SEARCH_UNREACHABLE"),
    ],
)
def test_search_failure(start, settings, caplog, status, code):
    fake = Offline()
    fake.status = status
    with fake.app(start, settings) as client:
        job = submit(client)
        assert job["error_code"] == code and job["retryable"]
        assert KEY not in str(job) + caplog.text
        assert not fake.pages


def test_unconfigured_and_limits(start, fake_model):
    with start() as client:
        response = client.post("/v1/jobs", headers=AUTH, json={"kind": "essay"})
        assert response.status_code == 503
        assert response.json()["error_code"] == "SEARCH_NOT_CONFIGURED"
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 0
        assert not fake_model.requests
        for args in [
            {"prompt": "甲" * 201},
            {"avoid_titles": ["题"] * 101},
            {"extra": 1},
        ]:
            assert (
                client.post(
                    "/v1/jobs", headers=AUTH, json={"kind": "essay", **args}
                ).status_code
                == 422
            )


@pytest.mark.parametrize(
    "count,replies,code",
    [
        (2, [PLAN], "ESSAY_NOT_ENOUGH_SOURCES"),
        (3, [PLAN, {**DRAFT, "markdown": "无有效引用[7]"}], "ESSAY_NO_CITATIONS"),
        (3, [PLAN, {**DRAFT, "markdown": "无有效引用![2](image:1)"}], "ESSAY_NO_CITATIONS"),
        (3, [{"queries": []}], "MODEL_BAD_RESPONSE"),
        (3, [PLAN, DRAFT, DRAFT], "MODEL_BAD_RESPONSE"),
    ],
)
def test_content_errors(start, settings, count, replies, code):
    fake = Offline()
    fake.count, fake.replies = count, list(replies)
    with fake.app(start, settings) as client:
        job = submit(client, avoid_titles=[DRAFT["title"]] if len(replies) == 3 else [])
        assert job["error_code"] == code and job["retryable"]


def test_settings(monkeypatch):
    for key in ["BREW_SETTINGS_FILE", "BREW_ROOT"]:
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        "BREW_API_TOKEN": "test",
        "BREW_DATA_DIR": "data",
        "BREW_OPENCODE_API_KEY": "test",
        "BREW_SEARCH_PROVIDER": "Tavily",
        "BREW_SEARCH_API_KEY": KEY,
    }.items():
        monkeypatch.setenv(key, value)
    settings = Settings.from_env()
    assert settings.search_configured and KEY not in repr(settings)
    assert not replace(settings, search_provider="unknown").search_configured


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1/",
        # Synthetic hosts from the RFC 1918 and RFC 6598 network definitions.
        f"https://{IPv4Network('10.0.0.0/8')[42]}/",
        f"https://{IPv4Network('192.168.0.0/16')[42]}/",
        "http://169.254.169.254/",
        f"https://{IPv4Network('100.64.0.0/10')[42]}/",
        "https://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fe80::1]/",
        "http://mixed.test/",
        "http://224.0.0.1/",
        "file:///test",
        "ftp://source.test/",
        "https://u:p@source.test/",
    ],
)
def test_disallowed_direct_and_redirect(target):
    seen = []

    def handle(req):
        seen.append(str(req.url))
        return httpx.Response(302, headers={"Location": target})

    pages = asyncio.run(
        sources.fetch_sources(
            [target, "https://bounce.test/"], httpx.MockTransport(handle)
        )
    )
    assert pages == []
    assert seen == [f"https://{PUBLIC}/"]


def test_redirect_limits_and_final_dedup():
    def handle(req):
        n = int(req.url.path[1:])
        if n:
            return httpx.Response(302, headers={"Location": f"/{n - 1}"})
        return page(0)

    def run(*ns):
        return asyncio.run(
            sources.fetch_sources(
                [f"https://source.test/{n}" for n in ns], httpx.MockTransport(handle)
            )
        )

    assert not run(6)
    assert [s.url for s in run(5, 0)] == ["https://source.test/0"]


def test_limits(monkeypatch):
    monkeypatch.setattr(sources, "MAX_BYTES", 128)
    monkeypatch.setattr(sources, "PAGE_SECONDS", 0.1)

    async def handle(req):
        if req.url.path == "/pdf":
            return httpx.Response(
                200, headers={"Content-Type": "application/pdf"}, content=b"pdf"
            )
        if req.url.path == "/large":
            return httpx.Response(200, html="<title>title</title><body>" + "x" * 129)
        await asyncio.sleep(1)
        return page(1)

    urls = ["https://source.test/" + path for path in ["pdf", "large", "slow"]]
    assert asyncio.run(sources.fetch_sources(urls, httpx.MockTransport(handle))) == []


def test_retries_same_job_after_search_recovers(start, settings):
    fake = Offline()
    fake.status = 429
    fake.replies.insert(0, PLAN)
    with fake.app(start, settings) as client:
        job = submit(client)
        assert job["retryable"]
        fake.status = 200
        path = "/v1/jobs/" + job["id"]
        folder = settings.data_dir / "jobs" / job["id"]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "stale.png").write_bytes(png())
        assert client.post(path + "/retry", headers=AUTH).status_code == 200
        assert wait_terminal(client, job["id"])["status"] == "succeeded"
        assert not folder.exists()
        assert client.get(path + "/files", headers=AUTH).json()["items"] == []


def test_cancel_during_illustration_never_publishes(start, settings):
    fake = Offline()
    fake.replies[1] = {**DRAFT, "images": [{"id": 1}, {"id": 2}],
                       "markdown": "![](image:1)![](image:2)" + DRAFT["markdown"]}
    pending = threading.Event()
    release = threading.Event()

    def web(req):
        if req.url.path == "/first":
            return httpx.Response(200, content=png(), headers={"Content-Type": "image/png"})
        if req.url.path == "/second":
            pending.set()
            release.wait(5)
            return httpx.Response(200, content=png("red"), headers={"Content-Type": "image/png"})
        return httpx.Response(200, html='<title>冰</title><article>冰<img src="/first"><img src="/second"></article>')

    fake.web = web
    with fake.app(start, settings) as client:
        job = client.post("/v1/jobs", headers=AUTH, json={"kind": "essay"}).json()
        path = "/v1/jobs/" + job["id"]
        try:
            assert pending.wait(5)
            assert client.get(path + "/files", headers=AUTH).json()["total"] == 0
            assert client.post(path + "/cancel", headers=AUTH).json()["status"] == "cancelled"
        finally:
            release.set()
    assert not (settings.data_dir / "jobs" / job["id"]).exists()


def test_only_first_five_results(start, settings):
    fake = Offline()
    fake.count = 7
    with fake.app(start, settings) as client:
        assert submit(client)["status"] == "succeeded"
    assert sorted(fake.pages) == ["/1", "/2", "/3", "/4", "/5"]


def test_oversized_chunked_page(monkeypatch):
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"<html><title>Example</title><body>"
            yield b"x" * 128
            pytest.fail("reader did not stop at the size limit")

    monkeypatch.setattr(sources, "MAX_BYTES", 128)
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200, headers={"content-type": "text/html"}, stream=Stream()
        )
    )
    assert asyncio.run(sources.fetch_sources(["https://source.test/"], transport)) == []


def test_fresh_dns_check_on_same_host_redirect(monkeypatch):
    answers = iter([PUBLIC, "127.0.0.1"])

    async def lookup(self, host, port, **kwargs):
        return [(None, None, None, "", (next(answers), port))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", lookup)

    def handle(request):
        assert request.url.host == PUBLIC and request.url.path == "/"
        return httpx.Response(302, headers={"Location": "/second"})

    assert (
        asyncio.run(
            sources.fetch_sources(["https://source.test/"], httpx.MockTransport(handle))
        )
        == []
    )

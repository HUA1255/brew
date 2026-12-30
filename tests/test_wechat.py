from dataclasses import replace

import httpx
import pytest
from helpers import AUTH, wait_terminal

SHORT = "https://mp.weixin.qq.com/s/test-article"
SN = "0123456789abcdef0123456789abcdef"
LONG = f"https://mp.weixin.qq.com/s?__biz=abc&mid=123&idx=1&sn={SN}"
IMAGE = "https://mmbiz.qpic.cn/example/1"
SCRIPT = f"""
<script>
var sn=180;
var biz="abc"; var mid="123"; var idx="1"; var sn="{SN}"; var ct="1700000000";
</script>
"""
PAGE = f"""
<meta name="author" content="示例作者">
<h1 id="activity-name">示例标题</h1><span id="js_name">示例号</span>
{SCRIPT}
<div id="js_content"><style>omit</style><h2>第一节</h2><p>开头</p>
<img data-src="{IMAGE}" src="placeholder"><script>omit</script>
<ul><li>项目</li></ul><blockquote>摘录</blockquote><img src="{IMAGE}2">
<video></video><mpvoice></mpvoice><p>结束</p></div>
"""


@pytest.mark.parametrize("url", [SHORT, LONG, f"分享 {SHORT}。"])
def test_resolve(start, url):
    def handle(req):
        assert str(req.url) in {SHORT, LONG}
        assert "cookie" not in req.headers
        return httpx.Response(200, text=PAGE)

    with start(link_transport=httpx.MockTransport(handle)) as client:
        data = client.post("/v1/resolve", headers=AUTH, json={"url": url}).json()
    assert data["platform"] == "wechat" and data["kind"] == "article"
    assert data["title"] == "示例标题" and data["account"] == "示例号"
    assert data["author"] == "示例作者" and data["canonical_url"] == LONG
    assert data["published_at"] == "2023-11-14T22:13:20+00:00"
    assert data["images"] == [IMAGE, IMAGE + "2"]
    assert data["text"].split("\n\n") == [
        "## 第一节",
        "开头",
        f"![]({IMAGE})",
        "- 项目",
        "> 摘录",
        f"![]({IMAGE}2)",
        "[嵌入视频]",
        "[嵌入音频]",
        "结束",
    ]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('biz="abc"', 'biz="bad value"'),
        ('mid="123"', 'mid="oops"'),
        ('idx="1"', 'idx="0"'),
        (f'sn="{SN}"', 'sn="invalid"'),
    ],
)
def test_bad_canonical_fields_keep_short_url(start, before, after):
    page = PAGE.replace(before, after)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, text=page))
    with start(link_transport=transport) as client:
        data = client.post("/v1/resolve", headers=AUTH, json={"url": SHORT}).json()
    assert data["canonical_url"] == SHORT


def test_collect_canonical_refetches_original_short_link(start, settings):
    calls = []

    def handle(req):
        calls.append(str(req.url))
        if str(req.url) == LONG:
            return httpx.Response(302, headers={"Location": "/captcha"})
        page = f'{SCRIPT}<div id="js_content">version {len(calls)}</div>'
        return httpx.Response(200, text=page)

    with start(
        app_settings=replace(settings, wechat_min_interval=0),
        link_transport=httpx.MockTransport(handle),
    ) as client:
        article = client.post("/v1/resolve", headers=AUTH, json={"url": SHORT}).json()
        assert article["canonical_url"] == LONG
        job = client.post(
            "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": LONG}
        ).json()
        assert wait_terminal(client, job["id"])["status"] == "succeeded"
        data = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()["result"]
        assert data["text"] == "version 2"
        assert calls == [SHORT, SHORT]


def test_collect_and_read(start, fake_model):
    def handle(req):
        if str(req.url) == SHORT:
            return httpx.Response(200, text=PAGE)
        assert req.headers["referer"] == "https://mp.weixin.qq.com/"
        mime = "image/jpeg" if str(req.url) == IMAGE else "image/png"
        return httpx.Response(200, content=b"offline", headers={"content-type": mime})

    with start(link_transport=httpx.MockTransport(handle)) as client:
        job = client.post(
            "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": SHORT}
        ).json()
        assert wait_terminal(client, job["id"])["status"] == "succeeded"
        data = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()["result"]
        assert [f["filename"] for f in data["files"]] == ["01.jpg", "02.png"]
        assert data["platform"] == "wechat" and data["images"] == [IMAGE, IMAGE + "2"]
        fake_model.vision_replies = ['{"text":"字","description":"图"}'] * 2
        read = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={
                "kind": "read_images",
                "source_job_id": job["id"],
            },
        ).json()
        assert wait_terminal(client, read["id"])["status"] == "succeeded"
        assert len(fake_model.vision_requests) == 2


@pytest.mark.parametrize(
    "url,body,code,retry",
    [
        (SHORT, "<script>TCaptcha()</script>", "WECHAT_VERIFICATION", True),
        (SHORT, "环境异常", "WECHAT_VERIFICATION", True),
        (SHORT, "该内容已被发布者删除", "WECHAT_DELETED", False),
        (SHORT, "内容违规", "WECHAT_BLOCKED", False),
        ("https://mp.weixin.qq.com/mp/appmsgalbum", "", "UNSUPPORTED_URL", False),
        ("https://mp.weixin.qq.com/", "", "UNSUPPORTED_URL", False),
    ],
)
def test_error(start, url, body, code, retry):
    calls = []

    def handle(req):
        calls.append(req)
        return httpx.Response(200, text=body)

    with start(link_transport=httpx.MockTransport(handle)) as client:
        job = client.post(
            "/v1/jobs", headers=AUTH, json={"kind": "collect", "url": url}
        ).json()
        done = wait_terminal(client, job["id"])
        assert done["error_code"] == code and done["retryable"] == retry
        assert len(calls) == int(bool(body))


def test_collection_without_model_key(start, settings, fake_model):
    def handle(req):
        if str(req.url) == SHORT:
            return httpx.Response(200, text=PAGE)
        return httpx.Response(
            200, content=b"original", headers={"content-type": "image/jpeg"}
        )

    config = replace(settings, opencode_api_key="", wechat_min_interval=0)
    with start(
        app_settings=config, link_transport=httpx.MockTransport(handle)
    ) as client:
        assert client.get("/v1/health", headers=AUTH).json()["ready"]
        article = client.post("/v1/resolve", headers=AUTH, json={"url": SHORT}).json()
        job = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={"kind": "collect", "url": article["canonical_url"]},
        ).json()
        assert wait_terminal(client, job["id"])["status"] == "succeeded"
        data = client.get(f"/v1/jobs/{job['id']}/result", headers=AUTH).json()["result"]
        assert data["text"] == article["text"]
        assert len(data["files"]) == 2
        for item in data["files"]:
            assert client.get(item["download_url"], headers=AUTH).content == b"original"
        read = client.post(
            "/v1/jobs",
            headers=AUTH,
            json={"kind": "read_images", "source_job_id": job["id"]},
        )
        assert read.status_code == 503
        assert read.json()["error_code"] == "MODEL_NOT_CONFIGURED"
        assert client.get("/v1/jobs", headers=AUTH).json()["total"] == 1
    assert not fake_model.requests

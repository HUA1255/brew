# Brew 接口说明

Brew 只提供 `/v1` HTTP 接口，所有接口都要带 `Authorization: Bearer <BREW_API_TOKEN>`。本文按能力列出请求和结果的格式；完整契约以仓库根目录的 [`openapi.json`](../openapi.json) 为准。

## 接口一览

- `GET /v1/health`：服务就绪、模型可达性、搜索配置、队列。
- `POST /v1/jobs`：提交任务，返回 `201` 和任务对象。
- `GET /v1/jobs`：列表，支持 `status`、`kind`、`limit`、`offset`。
- `GET /v1/jobs/{id}`：任务状态（`queued` / `running` / `succeeded` / `failed` / `cancelled`）。
- `GET /v1/jobs/{id}/result`：成功后的结果；未成功返回 `409`。
- `POST /v1/jobs/{id}/cancel`：取消排队中或运行中的任务，返回 `200` 和 `cancelled` 任务；其他状态返回 `409`。
- `POST /v1/jobs/{id}/retry`：重试失败且 `retryable=true` 的任务，复用同一任务 id，返回 `200` 和 `queued` 任务；其他状态返回 `409`。
- `DELETE /v1/jobs/{id}`：删除已结束的任务，返回 `204`；活动任务返回 `409`。
- `POST /v1/resolve`：同步解析小红书、公众号或 X 链接，返回对应平台的元数据和内容。
- `GET /v1/jobs/{id}/files`：列出采集任务下载到的文件。
- `GET /v1/jobs/{id}/files/{file_id}/content`：下载文件内容。
- `DELETE /v1/jobs/{id}/files/{file_id}`：删除一个已采集的文件。
- `PUT /v1/xiaohongshu/cookies`：手动上传小红书 cookie（请求体 `{"cookie": "..."}`），只写不读，返回 `204`。

### 联网写作（essay）

向 `POST /v1/jobs` 提交 `{"kind":"essay"}` 可自动选题。可选的 `prompt` 最多 200 字，`avoid_titles` 最多 100 个标题。例如：

```json
{"kind":"essay","prompt":"关于海洋","avoid_titles":["海底的湖泊"]}
```

轮询任务，依次可见 `plan`、`search`、`fetch`、`write`。成功后读取 `GET /v1/jobs/{id}/result`。以下为示意格式，使用保留示例域名。

```json
{
  "job_id": "example",
  "status": "succeeded",
  "kind": "essay",
  "result": {
    "kind": "essay",
    "title": "海冰下的世界",
    "markdown": "海冰下也有藻类生长。[1]",
    "references": [
      {"n": 1, "title": "冰下观测", "url": "https://example.org/ice", "site": "示例站",
       "author": null, "published_at": null, "accessed_at": "2026-12-14T00:00:00+00:00"}
    ]
  }
}
```

每次使用 3–5 条检索词，每条取前五个链接。搜索服务收到检索词，文本模型收到提示词、旧标题和网页摘录，请避免提交敏感信息。仅处理公网 HTTP(S) 的 HTML，最多跟随五次重定向，每跳重新核验域名解析。每页限 20 秒和 5 MiB，截取约 6000 字。跳过无法抓取的网页，按最终地址去重。至少需要三个可用网页，文章可只引用其中一部分。

`references` 只保留正文实际引用的网页，按首次出现从 1 编号。站名缺失时用域名。程序核对抓取记录和编号，仍应打开链接核实事实与论述。任务完成后可用 `DELETE /v1/jobs/{id}` 清理。

`GET /v1/health` 另有 `search` 字段，如 `{"configured":true,"provider":"tavily"}`。只检查本地配置，不调用搜索服务。任务失败时查看任务的 `error_code` 和 `retryable`。

| 错误码 | 原因 | 可重试 |
|---|---|---|
| `SEARCH_NOT_CONFIGURED` | 搜索密钥缺失或服务商不支持 | 否 |
| `SEARCH_UNAUTHORIZED` | 搜索凭证无效 | 是，先修正凭证 |
| `SEARCH_RATE_LIMITED` | 限流或配额用尽 | 是，等额度恢复 |
| `SEARCH_UNREACHABLE` | 请求失败或响应无效 | 是 |
| `ESSAY_NOT_ENOUGH_SOURCES` | 可用网页少于三个 | 是 |
| `ESSAY_NO_CITATIONS` | 正文没有有效引用 | 是 |

选题和写作阶段沿用 `MODEL_*` 错误。标题与旧标题相同时自动重写一次，仍重复则报 `MODEL_BAD_RESPONSE`。

### 摘要请求


```json
{
  "kind": "summary",
  "materials": [
    {"kind": "transcript", "content": "说话人 1：……"},
    {"kind": "text", "content": "笔记正文……"},
    {"kind": "ocr", "content": "## 图 1\n文字：……"}
  ],
  "type": "图文",
  "background": {"title": "图文标题", "author": "作者"}
}
```

`materials` 至少一份，`kind` 为 `transcript` / `text` / `ocr`；多份材料按提交顺序进入提示词，分别标注为「转写稿：」「正文：」「图上文字：」。`type` 为 `null` 或 `会议` / `口述灵感` / `课程讲座` / `视频` / `图文`；指定类型时跳过类型判断，直接使用该类型的提示词（`视频` 和 `图文` 使用「一句话概括 / 要点 / 可以怎么写」三节）。转写稿、正文、读图结果可以一起提交（混合笔记），只生成一份摘要。`background` 可选，只有提供的字段（`title` / `author`）才出现在提示词的背景块里。不指定类型时先让模型判断，判断不出按「会议」整理，并在 Markdown 开头注明。

结果：

```json
{
  "job_id": "…",
  "status": "succeeded",
  "kind": "summary",
  "result": {"type": "会议", "markdown": "## 结论\n…"}
}
```

所有错误统一为 `{"detail": "...", "error_code": "UPPER_SNAKE_CASE", "stage": "..."}`。模型失败映射为 `MODEL_UNREACHABLE` / `MODEL_UNAUTHORIZED` / `MODEL_UPSTREAM_ERROR` / `MODEL_BAD_RESPONSE`，任务标记为 `failed` 且 `retryable=true`。

### 采集（collect）

采集任务抓取一条小红书笔记的页面，解析元数据并下载原图；实况图连同短视频一起下载，纯视频笔记只返回 `video_url`、不下载图片。文件保存在服务端，`files` 是每个文件的元数据，可用 `GET /v1/jobs/{id}/files` 列出、用 `download_url` 下载（同一 Bearer token），保留期过后由清理任务删除。

```json
{"kind": "collect", "url": "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b?xsec_token=..."}
```

结果（`{job_id, status, kind, result}` 包装内）：

```json
{
  "note_id": "68a1b2c3d4e5f60718293a4b",
  "canonical_url": "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b?xsec_token=...",
  "kind": "image",
  "title": "周末散步",
  "desc": "沿着河边走了一圈",
  "author": "小林",
  "author_id": "5f1a2b3c4d5e6f708192a3b4",
  "published_at": "2025-11-24T16:00:00+00:00",
  "tags": ["散步", "城市"],
  "counts": {"liked": 1200, "collected": 34, "commented": 0, "shared": 3},
  "video_url": null,
  "files": [
    {
      "id": "…",
      "filename": "01.jpg",
      "content_type": "image/jpeg",
      "size_bytes": 183240,
      "sha256": "…",
      "created_at": "2025-11-26T08:00:00+00:00",
      "download_url": "/v1/jobs/<job_id>/files/<file_id>/content"
    }
  ]
}
```

`result.kind` 是笔记类型（`image` / `video` / `mixed`），不是任务类型。图片按 `imageList` 顺序下载，文件名形如 `01.jpg`；实况图的视频文件名带 `-live`（如 `01-live.mp4`）。纯视频笔记的 `files` 为空数组，视频地址在 `video_url`。`files` 与 `GET /v1/jobs/{id}/files` 的 `items` 一致。

### 读图（read_images）

读图任务把某次采集得到的图片交给云端视觉模型，逐张读出图片上的文字并概述内容。读图使用 `BREW_VISION_MODEL`，默认 `qwen-vl-max`；它必须是 opencode go 网关支持视觉输入的模型（可用 `BREW_VISION_MODEL` 换成网关上可用的其他视觉模型）。读图在云端完成，不使用本地 GPU。

```json
{
  "kind": "read_images",
  "source_job_id": "<collect 任务 id>",
  "file_ids": ["<文件 id>", "<文件 id>"]
}
```

`file_ids` 可以省略或为空数组，表示该采集任务的全部图片文件，按存储顺序；显式给出时按给出顺序去重后逐张处理。来源任务必须已经成功并且还有图片文件；未知文件或不属于该任务的文件返回 `404 FILE_NOT_FOUND`，非图片文件（如 `video/mp4`）返回 `422 INVALID_REQUEST`。

发给模型前，网关不接受的格式（HEIC/HEIF、AVIF 等）和超过 5 MiB 或长边 4096 的图会先解码并转成 JPEG；已经是 webp/png/jpeg/gif 且未超限的图原样发送。转换失败的单张图会标记为 `INVALID_IMAGE`（不可重试），不影响其余图片。

单张图读取失败（模型错误或图片无法解码）只在该图的 `error_code` / `error` 里记录，其余图片照常返回；只有全部图片都失败时任务才 `failed`。全部失败时沿用第一张图的错误码：`MODEL_*` 可重试，`INVALID_IMAGE` 不可重试。重试会重新读全部图片。

结果（`{job_id, status, kind, result}` 包装内）：

```json
{
  "source_job_id": "…",
  "images": [
    {"file_id": "…", "filename": "01.jpg", "text": "图上的文字", "description": "一句话描述", "error_code": null, "error": null},
    {"file_id": "…", "filename": "02.heic", "text": "", "description": "", "error_code": "INVALID_IMAGE", "error": "图片无法解码（格式不支持或文件损坏）：…"}
  ],
  "material": "## 图 1\n文字：…\n内容：…\n\n## 图 2\n…"
}
```

`material` 只拼接读取成功的图片，并按成功顺序重新编号；可以直接作为摘要任务的一份 `kind="ocr"` 材料（图上文字）提交，例如 `{"kind":"summary","materials":[{"kind":"ocr","content":"<material>"}],"type":"图文"}`。

### 公众号文章

`POST /v1/resolve` 传 `{"url":"https://mp.weixin.qq.com/s/example-id"}`，也支持 `/s?__biz=...&mid=...&idx=...&sn=...`。
返回 `platform=wechat`、`kind=article`、`canonical_url`、标题 `title`、公众号名 `account`、可空的 `author` 和 `published_at`、Markdown 正文 `text`、按正文顺序排列的 `images`。嵌入音视频只保留说明，`video_url` 为空。
用同一链接提交 `{"kind":"collect","url":"..."}`，结果额外包含按顺序命名的 `files`，可把任务 ID 作为 `read_images` 的 `source_job_id`。

页面参数有效且 `sn` 为 32 位十六进制时，`canonical_url` 返回长链接，否则保留请求链接。微信可能对长链接要求验证。每个服务进程在内存中保留最近 256 条长短链接对应关系，收到匹配的长链接时用原短链接重新抓取正文。服务重启或映射淘汰后，建议使用原短链接。

两个入口共享 `BREW_WECHAT_MIN_INTERVAL`（默认 6 秒）。主页和合集返回 400 `UNSUPPORTED_URL`，删除返回 404 `WECHAT_DELETED`，屏蔽返回 403 `WECHAT_BLOCKED`，均不可重试。验证页返回 503 `WECHAT_VERIFICATION`，正文缺失返回 502 `WECHAT_PARSE_FAILED`，可稍后手动重试。

### X 普通帖子和长文

`POST /v1/resolve` 传 `{"url":"https://x.com/example/status/123"}`，也支持 `twitter.com` 和 `mobile.twitter.com` 上的单条帖子。返回以下字段。

- `platform=x`，`kind` 为普通帖 `post` 或长文 `article`。有视频或 GIF 时，只有视频为 `video`，同时有配图为 `mixed`。
- `canonical_url`、显示名 `author`、用户名 `username`、发布时间 `published_at` 和 `counts`（点赞 `liked`、转发 `shared`、回复 `commented`、浏览 `views`，缺失值为 null）。
- `title` 为长文标题，普通帖为空。`text` 为帖子文字或带标题的 Markdown 长文，引用帖子单列为 `quote`（`author`、`username`、`text`），无引用时为空。
- `images` 按原文顺序列出图片。提交 `collect` 后结果另有 `files`，供 `read_images` 使用。`video_url` 为最高码率 MP4 直链或 null。Brew 不下载视频。

默认把用户名和帖子 ID 发给第三方 FxTwitter。可把 `BREW_X_API_BASE` 设为自建 FxEmbed 根地址，并设置 `BREW_X_API_HOST=fxtwitter.com`，或在实例中注册自己的域名。Host 只对主接口生效。主接口网络故障、5xx 或格式异常时，普通帖用帖子 ID 请求一次 X 官方嵌入接口。两条路径共享 `BREW_X_MIN_INTERVAL`（默认 6 秒），与公众号和小红书分别限速。

| HTTP | 错误码 | 含义 | 可重试 |
|---|---|---|---|
| 400 | `UNSUPPORTED_URL` | 主页、列表或搜索链接 | 否 |
| 404 | `X_DELETED` | 已删除或不存在 | 否 |
| 403 | `X_PROTECTED` / `X_SUSPENDED` | 受保护或账号停用 | 否 |
| 429 | `X_RATE_LIMITED` | 限流 | 是 |
| 502 | `X_ARTICLE_UNAVAILABLE` | 无法取得完整长文 | 是 |
| 502 | `X_UNAVAILABLE` | 两个接口均不可用 | 是 |

### 解析小红书链接

```json
{"url": "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b?xsec_token=..."}
```

支持 `xhslink.com` / `xhslink.cn` 短链，以及 `xiaohongshu.com` / `rednote.com` 的 `explore`、`discovery/item`、`user/profile/<作者>/<笔记>` 长链；完整 query（含 `xsec_token`）会保留在 `canonical_url` 里。短链会在同一次页面请求里跟随重定向，并复用返回的 HTML。主页、合集、搜索等非单条笔记链接返回 `UNSUPPORTED_URL`。

```json
{
  "platform": "xiaohongshu",
  "kind": "image",
  "canonical_url": "https://www.xiaohongshu.com/explore/68a1b2c3d4e5f60718293a4b?xsec_token=...",
  "title": "周末散步",
  "author": "小林",
  "published_at": "2025-11-24T16:00:00+00:00",
  "tags": ["散步", "城市"],
  "counts": {"liked": 1200, "collected": 34, "commented": 0, "shared": 3},
  "video_url": null
}
```

`kind` 为 `image`（图文/实况图）、`video`（纯视频）或 `mixed`（视频图集）。`video_url` 有原片 `originVideoKey` 时优先返回原片地址，否则返回 stream 中分辨率最高的一路；没有视频时为 `null`。

错误码（`stage` 均为 `resolve`）：

| HTTP | `error_code` | 说明 | 可重试 |
|---|---|---|---|
| 400 | `INVALID_URL` | 不是合法的小红书链接 | 否 |
| 400 | `UNSUPPORTED_URL` | 主页、合集、搜索等非单条笔记链接 | 否 |
| 502 | `DOWNLOAD_NETWORK_ERROR` | 页面网络请求失败 | 是 |
| 504 | `DOWNLOAD_TIMEOUT` | 页面请求超时 | 是 |
| 502 | `VIDEO_LOGIN_REQUIRED` | 落到登录页或安全验证页；最多一轮游客 cookie 升级后仍被拦 | 是 |

同一平台的页面请求之间至少间隔 `BREW_XHS_MIN_INTERVAL` 秒（包括游客 cookie 升级时对首页的请求）。媒体 CDN 下载最多 4 并发，不额外 sleep。验证页/登录页最多触发一轮 cookie 升级：请求首页拿游客 cookie，然后重试原链接一次；第二次仍被拦就直接返回 `VIDEO_LOGIN_REQUIRED`，绝不循环。页面抓取通过应用工厂注入的 fetcher 完成（生产使用 `curl_cffi` 的 Chrome 指纹；测试使用本地样例页面）。

# Brew 接口说明

Brew 只提供 `/v1` HTTP 接口，默认所有接口都要带 `Authorization: Bearer <TOKEN>`。本文按能力列出请求和结果的格式；完整契约以仓库根目录的 [`openapi.json`](../openapi.json) 为准。

## 访问权限

`BREW_API_TOKEN` 是安装时生成的全权令牌。升级后保留原权限。可另配 `BREW_BUSINESS_TOKEN` 供业务调用，使用独立生成的高强度随机串。默认模式下未配置时只有原令牌可用。业务令牌为空、含空格或非可见 ASCII 字符、与全权令牌相同时拒绝启动。

| 操作 | 业务令牌 | 全权令牌 |
|---|---|---|
| 健康、能力清单、解析、提交、列表、状态、结果和重试 | 允许 | 允许 |
| 文件列表与下载 | 允许 | 允许 |
| 上传 Cookie | 拒绝 | 允许 |
| 取消任务、删除任务或文件 | 拒绝 | 允许 |

业务令牌可读取节点上的全部任务与文件。迁移时，给业务调用方换发受限令牌，核对提交和下载后轮换原全权令牌，移除调用方保留的旧副本。切换到受信网络也要完成这一步。

显式选择 [Local 或 Trusted Network](../deploy/README.md#业务访问模式) 后，通过来源校验且未提供令牌的直连请求获得上表的业务权限。请求即使带有效业务令牌也须通过来源校验，否则返回 `403`。全权令牌保留原权限，应只用于管理。提供错误凭据不会退回来源授权。OpenAPI 快照描述默认 Token 模式。

需要令牌但未提供、令牌错误、重复提供或通过 URL 传递时，返回 `401` 和 `WWW-Authenticate: Bearer`。业务令牌请求管理操作时，在解析正文前返回 `403`，错误码为 `AUTH_FORBIDDEN`，阶段为 `auth`。

## 接口一览

- `GET /v1/health`：服务就绪、模型可达性、搜索配置、队列。
- `GET /v1/capabilities`：能力清单、配置就绪状态和外发类别。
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

### 采集与模型配置

`ready` 表示存储可用。解析、采集和下载原图不依赖模型或搜索。仅在模型密钥和文本模型名均非空时，健康检查才发出文本探测请求并缓存 30 秒。未配置时 `model.text.reachable` 为 `false`。`model.vision.configured` 只检查模型密钥和视觉模型名，`search.configured` 单独检查服务商和搜索密钥。

`summary` 和 `essay` 需要文本模型，`read_images` 需要视觉模型。未指定外发条件时，提交或重试缺少相应配置的任务返回 HTTP 503，`error_code` 为 `MODEL_NOT_CONFIGURED`，`stage` 为 `model`。`essay` 另需搜索，已配置文本模型但缺少搜索时返回 HTTP 503、`SEARCH_NOT_CONFIGURED` 和 `search`。两种情况都不会创建或重排任务。服务重启时，依赖缺失的未完成任务会标为失败且不可重试。

### 限定模型与搜索提供方

`GET /v1/capabilities` 成功时，在响应头中分别列出已配置且可安全表示的目标。清单 JSON 保持不变。只声明默认官方网关 `https://opencode.ai` 的 OpenCode Go 模型和内置搜索提供方 `tavily`。自定义网关不声明模型头。查询不发起外部探测。模型名是公开标识，请勿配置为凭据、地址或说明文字。

调用方可把需要的响应头原样带到 `POST /v1/jobs` 或 `POST /v1/jobs/{id}/retry`。需要限制目标时，如果对应响应头缺失，请停止提交。

| 任务 | 指定条件时必须提供的头 |
|---|---|
| `summary` | `X-Brew-Summary-Model` |
| `read_images` | `X-Brew-Vision-Model` |
| `essay` | `X-Brew-Summary-Model` 和 `X-Brew-Search-Provider` |
| `collect` | 不允许指定上述头 |

每种头只传一次。值须完整匹配 ASCII `[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}`，区分大小写。条件重复、缺项、无关、格式错误、配置未就绪或与现有目标不一致时返回 HTTP 412 和 `DESTINATION_MISMATCH`，不创建或重排任务，不回显原值。

首次指定的条件与任务一起保存。重试可以为旧任务增加条件，不能覆盖已有条件。省略请求头时仍核对原条件。执行前（包括重启恢复时）再次核对，若目标变化则不外发，任务进入 `failed`，错误码为 `DESTINATION_MISMATCH` 且不可重试。请重新确认目标后创建新任务。始终没有条件的任务沿用原有行为。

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
    "markdown": "![](image:1)\n\n海冰下也有藻类生长。[1]",
    "images": [{"file_id": "ice", "caption": "冰下藻类", "reference": 1}],
    "files": [
      {"id": "ice", "filename": "01.png", "content_type": "image/png",
       "size_bytes": 24000, "sha256": null, "created_at": "2026-12-14T00:00:00+00:00",
       "download_url": "/v1/jobs/example/files/ice/content"}
    ],
    "references": [
      {"n": 1, "title": "冰下观测", "url": "https://example.org/ice", "site": "示例站",
       "author": null, "published_at": null, "accessed_at": "2026-12-14T00:00:00+00:00"}
    ]
  }
}
```

每次使用 3–5 条检索词，每条取前五个链接。搜索服务收到检索词，文本模型收到提示词、旧标题、网页摘录及候选图片的图注、替代文本、上下文和尺寸，请避免提交敏感信息。仅处理公网 HTTP(S) 网页和图片，最多跟随五次重定向，每跳重新核验域名解析。每页限 20 秒和 5 MiB，截取约 6000 字。跳过无法抓取的网页，按最终地址去重。至少需要三个可用网页，文章可只引用其中一部分。

首图标记放在正文开头，配图标记独占一段。每个 `![](image:N)` 只出现一次，N 从 1 起，对应 `images` 第 N 项，最多四张。`caption` 是单行纯文字。每张图片的 `reference` 是必填正整数，对应正文实际引用的 `references.n`，调用方据此补来源。只选与正文直接相关且有助理解的参考网页图片。图片失败不影响短文，无图时 `images` 和 `files` 都为空数组，旧结果可缺省这两个字段。

按 `images[].file_id` 匹配 `files` 中的 `id`，带鉴权请求 `download_url` 即可下载。支持 JPEG、PNG、WebP 和 GIF，单张上限 8 MiB。图片随任务删除，也会依照文件保留期清理。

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
  "note_id": "68a1b2c3d4e5f60718293a4b",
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

响应顶层的 `note_id` 是所选笔记对象的字符串编号。解析和采集都按最终单篇链接的编号查找唯一匹配的笔记，直链原有编号也必须一致。短链以展开后的单篇链接为准。游客重试会保留已知的目标编号。页面中有多篇笔记时，排列顺序和默认选中项不影响选择。

首次解析后保存 `note_id` 和 `canonical_url`。采集或刷新过期的 `video_url` 时，使用该 `canonical_url` 提交 `collect` 或再次请求 `POST /v1/resolve`，核对采集结果或新解析响应中的 `note_id` 与首次一致后再使用媒体。每次独立提交短链都会重新展开，不能据此假定仍是同一篇。

`kind` 为 `image`（图文/实况图）、`video`（纯视频）或 `mixed`（视频图集）。`video_url` 有原片 `originVideoKey` 时优先返回原片地址，否则返回 stream 中分辨率最高的一路；没有视频时为 `null`。

错误码（`stage` 均为 `resolve`）：

| HTTP | `error_code` | 说明 | 可重试 |
|---|---|---|---|
| 400 | `INVALID_URL` | 不是合法的小红书链接 | 否 |
| 400 | `UNSUPPORTED_URL` | 非单篇链接、跳转后编号改变，或笔记对象与目标不符、编号冲突、匹配不唯一 | 否 |
| 502 | `DOWNLOAD_NETWORK_ERROR` | 页面网络请求失败 | 是 |
| 504 | `DOWNLOAD_TIMEOUT` | 页面请求超时 | 是 |
| 502 | `VIDEO_LOGIN_REQUIRED` | 落到登录页或安全验证页；最多一轮游客 cookie 升级后仍被拦 | 是 |

同一平台的页面请求之间至少间隔 `BREW_XHS_MIN_INTERVAL` 秒（包括游客 cookie 升级时对首页的请求）。媒体 CDN 下载最多 4 并发，不额外 sleep。验证页/登录页最多触发一轮 cookie 升级：请求首页拿游客 cookie，然后重试原链接一次；第二次仍被拦就直接返回 `VIDEO_LOGIN_REQUIRED`，绝不循环。页面抓取通过应用工厂注入的 fetcher 完成（生产使用 `curl_cffi` 的 Chrome 指纹；测试使用本地样例页面）。

## 能力清单

成功时，`200` 响应恰好包含一个 `X-Node-Access-Mode` 头。值为节点当前生效的业务访问模式 `token`（默认）、`local` 或 `trusted_network`。允许来源即使携带有效 Bearer，返回值仍为配置的模式。拒绝请求时不返回此头。调用方可直接用这次响应核对预期模式，发现不一致时暂停提交并检查配置，无需匿名探测。

[`GET /v1/capabilities` 合成响应](../tests/samples/capabilities/manifest.json) 描述内容节点会处理的材料。查询只读取本地配置和实例标识，不探测模型、平台或搜索服务，也不返回登录状态或凭据。

- 只接受 `document=node.manifest`、协议 `protocol=1` 和已知能力主版本 `major=1`。调用方按已知 `binding` 选择适配器，不能把它当作请求地址。
- `instance_id` 在首次打开任务库时生成并保存在库中，重启或升级后沿用。新建独立实例应使用新任务库，复制数据库会复制标识。这里虚构为 `content-b`。`product_version` 对应健康响应的 `version`（来自 `brew.__version__`），样例取 `1.0.0`。
- `revision` 是该实例静态声明的单调版本，本版为 1，合成示例取 12。排队、健康和各项 `ready` 的变化不递增版本。`ready` 只表示当前能否接这类工作，不保证某次请求成功。
- `platforms` 列出解析和采集支持的 `xiaohongshu`、`wechat` 和 `x`，不保证某篇内容可访问。公众号采集优先复用原链接。
- `accepts` 和 `produces` 列出可能的材料类型。例如媒体直链仅在有视频时返回。必填项与数量仍按各业务接口约定。

| 能力 | 现有操作和就绪条件 | 数据去向 |
|---|---|---|
| `link.resolve` | 同步解析链接，返回元数据和可选直链。示例可用 | `external_site` 向来源站或解析服务发送链接或作品标识 |
| `content.collect` | `collect` 采集正文和附件，产生本实例的采集引用。示例可用 | `external_site` 还包括媒体下载站 |
| `text.summarize` | `summary` 需文本模型，示例可用 | `external_text_model` 收到提交的材料和背景 |
| `image.read` | `read_images` 需视觉模型，示例未就绪 | `external_vision_model` 收到选中的图片 |
| `research.essay` | `essay` 内部执行联网搜索，需要文本模型和搜索配置。示例缺少搜索配置，无独立搜索路由 | `external_search` 收到检索词，`external_site` 收到网页请求，`external_text_model` 收到提示、旧标题和摘录 |

清单的 `search` 字段只描述 `research.essay` 的内部检索阶段。它接收检索词（`search.query`），输出待抓取的候选链接（`link.url`）。`search.ready` 只表示搜索配置就绪，不保证外部服务可用。该阶段没有独立的 `binding`，不能单独派单。两份示例中，摘要和短文共享文本模型。默认示例有文本模型但缺搜索配置，无模型示例有搜索配置但缺文本模型，两种情况下短文都未就绪。

读图依赖同一实例的采集（`same_instance`）。调用方从 `collection.ref` 核对采集实例，再把采集任务号作为 `source_job_id` 提交。旧接口不传实例标识，即使任务号相同，调用方也必须拒绝跨实例读图。

清单只描述业务能力。`GET /v1/health` 属于诊断，服务就绪、文本模型可达、视觉模型和搜索已配置是不同信号。文件列表与下载是独立的读取操作。上传 Cookie 属于凭据更新，取消任务会中止工作，删除任务或文件属于破坏性管理操作。不能从业务能力推定这些操作的权限。

### 复现边界情况

- [无模型配置](../tests/samples/capabilities/no_models.json)只保留解析和采集就绪。即使单独配置了搜索，联网写作仍需要文本模型。
- 无配图时，采集结果 `result.files` 为空，可跳过读图。若原本有图片，不能只看当前文件列表推断无配图。
- [部分读图失败](../tests/samples/capabilities/partial_read.json)是现有任务结果。整体成功时仍需逐图检查错误，摘要材料只包含成功内容。
- [附件不完整](../tests/samples/capabilities/incomplete_attachments.json)将采集时保存的必需文件编号与当前文件列表 `listing` 对照。这里只有 `listing` 是接口响应。第二份附件缺失，即使列表总数吻合也不能确认完整。先从 `result.files` 保存必需图片编号，排除视频。核对当前列表后显式传入 `file_ids`，省略或传空列表只会读取当前存在的所有图片。下载时仍需核对文件内容。

在已安装开发依赖的仓库根目录运行以下测试，使用合成数据和模拟服务，无需真实账号或联网。

```sh
python -m pytest -q tests/test_capabilities.py tests/test_openapi_snapshot.py tests/test_collect.py tests/test_read_images.py
```

# Brew 设计说明

[← 返回 README](../README.md) · [English](design.en.md)

为什么这样设计，一个任务怎么走完，接下来做什么。

## 选型与理由

### 产品形态：只提供接口的内容节点

Brew 是从网关 home 里拆出来的。原来 home 既做编排，又背着抓取、提示词和模型调用，职责越来越杂。按“网关只编排、节点做加工”的分层，凡是要联网抓取或调大模型的能力都放进 Brew。

**为什么只做接口**
- 抓取和摘要是被调用的能力，调用方可能是网关、脚本或 AI Agent，没有必要再做一个工作台。
- Brew 用结构化 JSON 返回任务结果，原图等文件单独下载。结果怎么展示由调用方决定，换一个前端也不用改它。
- 和 BeeBox 用同一种任务接口，网关只需要一套调用、轮询和重试代码。

### 小红书抓取：移植 XHS-Downloader

| 环节 | 选择 | 理由 |
| --- | --- | --- |
| 解析核心 | 移植 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（GPL-3.0） | 链接规则、页面状态解析、原图和视频地址的取法都经过大量用户验证；按 Brew 的 HTTP 服务形态拆成小模块重写，对应关系见 [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) |
| 请求 | `curl_cffi` 模拟 Chrome 指纹 | 普通 HTTP 客户端容易被直接拦下 |
| cookie | 默认不带；被拦时自动拿一次游客 cookie；仍不行再由用户手动上传 | 不做扫码登录，不保存账号；cookie 单独存文件，更新后不用重启 |
| 频率 | 页面请求默认至少间隔 6 秒，遇到网络连接错误时换新会话重试一次 | 对平台友好，也降低被封的风险 |
| 不做 | 评论、签名接口、批量采集 | 评论要走签名接口，难度高、风险大，也超出个人整理的需要 |

### 模型：云端网关，不用本地 GPU

摘要、写作和读图都走 [opencode go](https://opencode.ai) 的 OpenAI 兼容接口，摘要和写作默认用 `deepseek-v4.1-flash`，读图用 `qwen-vl-max`，都可以换。家里唯一的 GPU 留给语音转写；文本和视觉模型用云端的，质量更好，也不用管显存。

### 部署：Windows 原生服务

| 选择 | 理由 |
| --- | --- |
| Windows 原生运行，依赖由 **uv** 锁定 | 和 BeeBox 跑在同一台主机上，用同一套工具链；`uv sync --frozen` 保证线上和开发环境一致 |
| 用 **WinSW** 托管为系统服务 | 开机自启、不需要登录、崩溃后 5 秒自动重启；WinSW 下载后校验 SHA256 |
| 按 **git tag** 部署，也可以跟随 `main` | 用 tag 固定版本，省略 `-Tag` 跟随远端默认分支，`/v1/health` 报告部署的 commit |
| 端口、目录、服务名都和 BeeBox 分开 | 端口 `17498`、根目录 `C:\Brew`、服务名 `Brew`；安装脚本检查冲突 |

### 技术栈

| 层 | 选择 | 理由 |
| --- | --- | --- |
| Web 框架 | FastAPI + Uvicorn | 原生生成 OpenAPI，接口契约做成快照测试 |
| 存储 | SQLite + 本地数据目录 | 单机部署不需要独立的数据库进程 |
| 任务执行 | 进程内单线程 worker | 任务量小，一次一个最简单，也天然控制了对平台和模型的请求频率 |
| 抓取 | curl_cffi + httpx + lxml | 小红书用 Chrome 指纹，公众号、X 和写作参考网页用 httpx，HTML 用 lxml 解析 |
| 模型调用 | httpx | OpenAI 兼容接口，测试里用 `MockTransport` 做假模型 |
| 图片 | Pillow + pillow-heif | 把模型不支持的格式转成 JPEG |
| 依赖管理 | uv + `uv.lock` | 可复现、安装快 |

### 安全与数据

- **默认所有接口都要 Bearer token**，包括 `/v1/health`；不接受放在 URL 参数里的 token，避免它出现在日志里。
- `/docs`、`/redoc`、`/openapi.json` 默认关闭，契约以仓库里的 `openapi.json` 快照为准。
- 服务安装后，模型 key、搜索 key 和 token 放在 `secrets\settings.env`，小红书 cookie 放在 `secrets\xiaohongshu-cookies.txt`。只有 SYSTEM 和 Administrators 能读 `secrets` 目录。
- 联网写作时，Tavily 收到检索词，文本模型收到提示词、旧标题和网页摘录。请避开敏感信息。
- cookie 上传接口**只写不读**，`/v1/health` 最多报告 cookie 来源（`absent` / `guest` / `uploaded`）。
- 采集的文件默认保留 30 天，到期自动清理；调用方也可以随时删除任务和文件。

## 整体架构

### 分层总览

图里以小红书笔记为例。公众号和 X 也走解析、采集和读图这条路。联网写作单独检索和抓取网页，和摘要共用文本模型。

[![Brew 架构：接口接收链接和材料，任务队列依次执行采集、读图、摘要和联网写作，结果与文件存在本机](assets/architecture.png)](assets/architecture.svg)

### 一条笔记怎么走

```text
POST /v1/resolve（同步）        识别链接 → 抓取页面 → 解析出类型、元数据、视频地址
POST /v1/jobs {kind: collect}   → queued
  └─ worker                     抓页面 → 解析 → 最多 4 并发下载原图和实况视频 → 记录文件
  └─ succeeded                  结果：正文、话题、作者、互动数、files[]；文件 30 天后清理
POST /v1/jobs {kind: read_images, source_job_id}
  └─ worker                     逐张：不支持的格式转 JPEG → 视觉模型读文字和内容
  └─ succeeded                  结果：每张图的文字和描述，拼好的 material
POST /v1/jobs {kind: summary, materials: [转写稿 / 正文 / 图上文字]}
  └─ worker                     （没给类型时）判断类型 → 按类型的提示词生成摘要
  └─ succeeded                  结果：{type, markdown}
```

小红书视频笔记和 X 视频帖只解析出 `video_url`，不下载视频。调用方把它交给语音转写服务，转写稿再作为一份 `transcript` 材料交回 Brew 做摘要。公众号的嵌入音视频只在正文里保留说明。

联网写作可以直接提交 `essay`，依次选题、检索、抓网页、写作。结果里的 `markdown` 用 `[1]` 这样的编号标出引用，出处单列在 `references` 里。

### 关键设计

**① 所有能力共用一个任务资源**

对外只有 `/v1/jobs`（用 `kind` 区分 `summary` / `collect` / `read_images` / `essay`），状态只有五个：`queued / running / succeeded / failed / cancelled`。细节放在 `stage`、`error_code`、`retryable` 里，错误格式统一为 `{detail, error_code, stage}`。这套形式和 BeeBox 一样，调用方只需要一套轮询逻辑。

**② 抓取通过注入的 fetcher 完成**

公众号、X、搜索和网页请求通过可注入的 httpx 传输层发出，小红书通过应用工厂注入的 fetcher 抓取：生产用 `curl_cffi`，测试用本地样例页面。测试时连搜索结果和参考网页也用本地样例，全部测试都能离线跑。

**③ 部分失败不拖累整体**

读图时一张图失败，只在这张图的结果里记错误码，其余图照常返回；全部失败才让任务失败。模型网关返回的错误原因会写进日志，方便判断是格式问题还是额度问题。

**④ 重启后接着跑**

任务和状态都在 SQLite 里。服务重启时，排队中的任务按原顺序继续，运行中的任务从头重新执行。

**⑤ 接口契约即快照**

仓库根目录的 `openapi.json` 是提交进仓库的接口快照，实现与快照不一致时测试直接失败。

### 目录结构

```text
brew/
  api/          /v1 路由：health、jobs、files、resolve、cookies
  xhs/          小红书链接识别、页面抓取、状态解析、媒体地址、cookie（移植自 XHS-Downloader）
  links.py      公众号和 X 链接的解析入口与配图下载
  wechat.py     公众号正文和配图
  xposts.py     X 帖子、长文和视频直链
  worker.py     进程内 worker，按 kind 分发任务
  collect.py    采集与下载
  vision.py     读图：格式转换、提示词、结果解析
  summary.py    类型判断与按类型的摘要提示词
  essay.py      选题、写作与引用编号
  search.py     用 Tavily 搜索候选链接
  sources.py    抓取网页、提取正文和出处
  llm.py        OpenAI 兼容的模型客户端
  store.py      SQLite 任务表与文件表
  retention.py  过期文件清理
tests/          离线测试与小红书样例页面
deploy/         安装脚本、WinSW 模板、部署说明
docs/           接口说明、Agent 用的 issue 和标签约定
openapi.json    接口契约快照
```

## 已知限制

- **平台**：支持公众号文章、X 帖子和小红书（含 rednote.com）。只处理单条链接，主页、合集、搜索链接直接拒绝。
- **依赖非公开页面**：解析依赖小红书网页里的页面状态，平台改版可能导致失效；登录墙和安全验证页只尝试一轮游客 cookie，仍被拦就报 `VIDEO_LOGIN_REQUIRED`，需要手动上传 cookie。
- **视频**：除实况图里的短视频外，只返回可用的直链，不下载、不转写。直链有效时间只抽查过 3 条小红书视频，1 小时 19 分后仍可用。
- **联网写作**：只抓取能直连的公网 HTML 页面，重定向时逐跳检查地址。去重后可用网页少于 3 篇就报 `ESSAY_NOT_ENOUGH_SOURCES`。引用编号能和抓到的网页对上，文中的说法还要自己核实。
- **评论**：不取评论。
- **模型**：只支持 opencode go 网关的 OpenAI 兼容接口；读图模型必须支持图片输入。
- **队列**：单 worker，一次只跑一个任务，没有优先级。
- **用户**：支持全权令牌和可选的受限业务令牌，不区分用户或隔离各自的数据。请勿直接向公网开放。
- **部署**：服务化部署只支持 Windows；macOS、Linux 可以前台运行和开发。

## 路线图

**近期**
- **视频直链时效**：补测 +6 小时、+24 小时的有效性，决定调用方要不要尽快取视频。

**以后**
- 更多内容平台，每个平台一套链接规则和解析器。
- 网页正文抓取，作为摘要的一种材料。

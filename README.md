<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" alt="Brew：把链接和素材酿成可用的内容。小红书链接、图片和转写稿经过解析、采集、读图和摘要，变成结构化的 JSON" width="100%">
</picture>

**自己部署的内容节点。**

小红书链接、公众号文章、X 帖子、图片、转写稿和正文进去，出来的是笔记元数据、原图、图上文字和按类型整理好的摘要。也可以给个题目，让 Brew 联网查资料，写一篇带出处的中文短文。<br>
任务结果都是结构化 JSON，抓取和模型调用都由你自己的机器发起，不需要 GPU。

<p><a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square" alt="license"></a> <img src="https://img.shields.io/badge/stack-FastAPI_·_SQLite-0b84fe?style=flat-square" alt="stack"> <img src="https://img.shields.io/badge/version-1.0.0-blue?style=flat-square" alt="version"> <img src="https://img.shields.io/badge/platform-Windows_·_no_GPU-555?style=flat-square" alt="platform"></p>

<p><a href="README.en.md">English</a> · <a href="#快速上手">快速上手</a> · <a href="#ai-agent-部署指南">AI Agent 部署</a> · <a href="docs/api.md">接口说明</a> · <a href="deploy/README.md">部署与运维</a></p>

</div>

---

> **免责声明**：Brew 只用于个人学习和整理自己收藏的内容。抓取小红书、公众号和 X 内容时请遵守平台的用户协议和 robots 规则，控制请求频率（默认每次页面请求至少间隔 6 秒），不要用于批量采集、转载或商业用途。X 链接默认交给第三方 FxTwitter 解析，普通帖子可能回退到 X 官方嵌入接口。由此产生的后果由使用者自负。

## 为什么选 Brew

| | |
| --- | --- |
| 📚 **联网写作** | 提交 `{"kind":"essay"}` 自动选题，也可以用 `prompt` 给个方向、用 `avoid_titles` 避开写过的题目。只列出抓到正文且文中引用过的网页，按首次引用顺序编号，见[接口说明](docs/api.md#联网写作essay) |
| 🔗 **链接直接解析** | 粘贴 App 里分享的 `xhslink` 短链、`xiaohongshu.com` 或 `rednote.com` 长链，同步返回笔记类型、标题、作者、话题、互动数和视频地址。公众号单篇文章返回 Markdown 正文和有序配图，采集后可直接读图。X 支持普通帖子和长文，带视频或 GIF 时返回 MP4 直链 |
| 🖼️ **原图采集** | 下载小红书无水印原图和实况图里的短视频，按原文顺序保存公众号和 X 的配图。文件留在服务端，凭同一个 token 下载，默认 30 天后自动清理 |
| 👀 **读图** | 云端视觉模型逐张读出图上的文字并概述内容；HEIC、AVIF 和超大图先转成 JPEG；单张失败不拖累其余图片 |
| 📝 **按类型摘要** | 会议、口述灵感、课程讲座、视频、图文各有一套提示词；不指定类型时先让模型判断，判断不出按会议整理并注明 |
| 🧺 **多份材料一起摘** | 转写稿、正文、图上文字可以一起提交，图文加视频的混合笔记只出一份摘要 |
| 🔌 **一套任务接口** | 统一的 `/v1/jobs`，用 `kind` 区分能力；提交、轮询、取结果、取消、重试的写法和 [BeeBox](https://github.com/HUA1255/beebox) 一样 |
| 💪 **重启不丢任务** | 任务落在 SQLite 里，服务重启后排队和运行中的任务自动重新执行 |
| 🔒 **凭证只写不读** | 默认所有接口都要 Bearer token；模型 key 和小红书 cookie 不出现在任何响应、日志和错误里 |
| 🛠️ **省心的运维** | 作为 Windows 服务运行，开机自启、崩溃 5 秒后自动重启；一个脚本完成首次安装和升级，先 `-DryRun` 看计划 |

## 实测表现

数据来自部署在家用 Windows 主机上的真实运行：

- **30 条真实笔记**（15 条图文、15 条视频）全部解析成功；`xhslink` 短链和 `rednote.com` 长链都能解析，主页、合集链接按约定拒绝。
- **一条 9 张图的图文笔记**：解析加采集一次完成，9 个文件全部下载。
- **HEIC 图**：模型网关拒收 HEIC，转成 JPEG 后重读成功，读出 366 字的图上文字。
- **视频直链**：解析出的 `video_url` 交给 BeeBox 的媒体直链任务，转写成功；1 小时 19 分钟后复查，3 条直链仍然可用。
- **测试**：测试全部离线运行，不需要网络、模型 key 和真实小红书页面。

## 适合用来做什么

- **整理收藏的笔记**：把收藏的小红书笔记、公众号文章和 X 帖子变成带配图、图上文字和摘要的素材，放进自己的笔记库。
- **给短文找出处**：给个方向，让 Brew 检索、读网页、写初稿，再按文中的编号点开原文核对。
- **视频笔记转文字**：Brew 解析出视频直链，交给语音转写服务（比如 BeeBox），再把转写稿交回 Brew 做摘要。
- **录音摘要**：把会议、讲座、口述的转写稿交给 Brew，按类型整理成结构化的 Markdown。
- **给 AI Agent 加上“看”和“读”的能力**：Agent 调用 `/v1` 拿到结构化的笔记、图上文字和摘要，再做检索、写作或问答。

Brew 是 DSH 系统里的内容节点。DSH 是一套自用的内容工作流：前端负责录音、素材和写作；网关 home 负责编排任务，把转写交给语音节点 [BeeBox](https://github.com/HUA1255/beebox)，把抓取、读图和摘要交给 Brew。Brew 只提供通用的 `/v1` 接口，不依赖 DSH 的其他部分，单独部署也能用。

---

## 目录

1. [快速上手](#快速上手)
2. [AI Agent 部署指南](#ai-agent-部署指南)
3. [方案选型与理由](#方案选型与理由)
4. [整体架构](#整体架构)
5. [已知限制](#已知限制)
6. [路线图](#路线图)
7. [配置、接口与开发](#配置接口与开发)

---

## 快速上手

**运行要求**：Windows 10/11 或 Windows Server、[uv](https://docs.astral.sh/uv/)、Git for Windows。`main` 上纯采集无需模型密钥。读图、摘要和联网写作需要 [opencode go](https://opencode.ai) 的 API key。Python 3.12 由 uv 按锁文件准备，不需要 GPU。只有联网写作还需要 Tavily 的 `BREW_SEARCH_API_KEY`，见[启用联网写作](deploy/README.md#启用联网写作)。

**选版本**：下面的安装命令固定在 `v1.0.0`。免模型密钥采集、公众号、X、HEIC 转换和联网写作都是这个版本之后加的。要用这些功能，在 `main` 分支运行安装脚本，去掉命令末尾的 `-Tag v1.0.0`。

**生产安装**（注册为 Windows 服务，开机自启、崩溃自动重启），在仓库根目录用管理员 PowerShell 执行：

```powershell
# 在 main 上纯采集时省略下一行
$env:BREW_OPENCODE_API_KEY = "<opencode go 的 key>"
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag v1.0.0
```

安装脚本生成随机 token，写在 `C:\Brew\secrets\settings.env`。所有接口都要带这个 token：

```powershell
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

**解析并采集一条笔记**：

```powershell
$url = 'https://www.xiaohongshu.com/explore/<笔记 id>?xsec_token=...'
$note = Invoke-RestMethod -Method Post -ErrorAction Stop -Headers $h -ContentType 'application/json; charset=utf-8' `
  -Body (@{ url = $url } | ConvertTo-Json) http://127.0.0.1:17498/v1/resolve
$job = Invoke-RestMethod -Method Post -ErrorAction Stop -Headers $h -ContentType 'application/json; charset=utf-8' `
  -Body (@{ kind = 'collect'; url = $note.canonical_url } | ConvertTo-Json) http://127.0.0.1:17498/v1/jobs
$jobUrl = "http://127.0.0.1:17498/v1/jobs/$($job.id)"
while ($job.status -in 'queued', 'running') {
  Start-Sleep -Seconds 2
  $job = Invoke-RestMethod -Headers $h -Uri $jobUrl -ErrorAction Stop
}
if ($job.status -ne 'succeeded') { throw "$($job.status) $($job.error_code)" }
Invoke-RestMethod -Headers $h -Uri "$jobUrl/result" -ErrorAction Stop
```

在 `main` 上，把 `$url` 换成公众号文章或 X 单条帖子的链接也可以。采集到图片后，提交 `{kind: "read_images", source_job_id: <采集任务 id>}` 读图，再把读图结果里的 `material` 作为一份 `kind: "ocr"` 材料提交摘要任务。各任务的请求和结果格式见[接口说明](docs/api.md)。

**开发或临时运行**：

```powershell
uv sync
$env:BREW_API_TOKEN = "换成一个随机串"
$env:BREW_DATA_DIR = "C:\Brew\data"
# 纯采集省略下一行
$env:BREW_OPENCODE_API_KEY = "<opencode go 的 key>"
uv run python -m brew.server --host 127.0.0.1 --port 17498
```

完整的安装参数、升级、卸载、凭证文件和日志见 [deploy/README.md](deploy/README.md)。

---

## AI Agent 部署指南

Brew 的安装、升级和验证全部脚本化，每一步都有可以检查的结果，适合交给 Claude Code、Codex 等编程 Agent 来完成。

### 发给 Agent 的提示词

在目标 Windows 机器上打开 Agent，把下面这段话发给它：

```text
请在这台 Windows 机器上部署 Brew（https://github.com/HUA1255/brew）。
先完整阅读仓库 README.md 的「AI Agent 部署指南」和 deploy/README.md，再按步骤执行。
规则：
1. 需要管理员权限、会注册或修改系统服务的步骤，先说明要做什么，等我确认后再执行。
2. 每一步都用指南里的检查方法确认结果，失败时先看日志定位原因，不要跳过或绕过检查。
3. 不要打印、记录或提交 token、模型 key、搜索 key 和任何 cookie。
4. 模型和搜索的 key 由我自己设置到环境变量或 settings.env 里，不要向我索要明文。
5. 完成后告诉我：安装的版本、服务状态、/v1/health 的结果，以及测试任务的结果。
```

### Agent 执行步骤

以下步骤写给 Agent 看。每一步都有“检查”项，满足后再进入下一步。

**1. 检查环境（只读）**

```powershell
[System.Environment]::OSVersion.Version
uv --version
git --version
Get-NetTCPConnection -LocalPort 17498 -State Listen -ErrorAction SilentlyContinue   # 应为空
```

检查：上面每条命令都正常输出，17498 端口没有被占用。缺 uv 或 Git 时，先告诉用户，由用户决定是否安装。

**2. 获取代码并切到最新发布版本**

需要免模型密钥采集、公众号、X、HEIC 转换或联网写作时，保留 `main` 分支，跳过下面最后两行。

```powershell
git clone https://github.com/HUA1255/brew.git
Set-Location brew
$tag = git describe --tags '--abbrev=0'
git checkout $tag
```

检查：`git status` 干净，当前分支为 `main` 或已切到指定的 tag。

**3. 预演安装（不改动机器）**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -DryRun
```

检查：退出码为 0，输出列出了全部安装步骤和将写入的 settings 键，并且没有创建 `C:\Brew`。

**4. 正式安装（需要管理员，先征得用户确认）**

`main` 上纯采集可跳过设置密钥。旧版本或需要模型时，请用户先在当前会话设置 `BREW_OPENCODE_API_KEY`，或提前写进 `C:\Brew\secrets\settings.env`。要用联网写作，再设置 `BREW_SEARCH_API_KEY`。如果第 2 步保留了 `main`，执行时去掉 `-Tag $tag`。

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag $tag
```

检查：

```powershell
Get-Service Brew                                     # Status 为 Running
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

`/v1/health` 返回 200，核对 `commit`，确认 `ready=true`。按需核对文本模型和视觉模型状态。需要联网写作时，再看 `search.configured` 是否为 `true`。这里仅检查搜索配置，不验证密钥。token 只放进当前会话的环境变量，不要输出到屏幕。

**5. 端到端验收**

纯采集按[快速上手](#快速上手)解析并采集，经结果中每个 `download_url` 带上 Bearer token 下载原图并核对内容。仅在配置文本模型并允许调用时才测试摘要。

```powershell
$body = @{ kind = 'summary'; type = '会议'; materials = @(@{ kind = 'transcript'; content = '说话人 1：下周三之前把方案定下来。' }) } | ConvertTo-Json -Depth 4
$job = Invoke-RestMethod -Method Post -ErrorAction Stop -Headers $h -ContentType 'application/json; charset=utf-8' -Body $body http://127.0.0.1:17498/v1/jobs
$jobUrl = "http://127.0.0.1:17498/v1/jobs/$($job.id)"
while ($job.status -in 'queued', 'running') {
  Start-Sleep -Seconds 2
  $job = Invoke-RestMethod -Headers $h -Uri $jobUrl -ErrorAction Stop
}
if ($job.status -ne 'succeeded') { throw "$($job.status) $($job.error_code)" }
(Invoke-RestMethod -Headers $h -Uri "$jobUrl/result" -ErrorAction Stop).result
```

检查：任务状态变为 `succeeded`，结果里有 `type` 和 `markdown`。完成后用 `DELETE /v1/jobs/{id}` 删掉测试任务。小红书链接的验收请用户提供一条自己的笔记链接，按[快速上手](#快速上手)里的命令执行。

**6. 升级**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -Tag '<新版本>'
```

跟随 `main` 升级时省略 `-Tag '<新版本>'`。脚本会停服务、更新代码、重新同步依赖、保留现有 token、key 和模型配置，再重启服务并做健康检查。回滚到已发布版本就用对应的 tag 再跑一遍。

### 出问题时

- 先看 `C:\Brew\logs\brew-server.log`，服务起不来时看同目录的 `BrewService.err.log` 和 `BrewService.wrapper.log`。
- 读图失败时，日志里有模型网关返回的原因（截断到 500 字，不含图片和 key）。
- 公众号长链接要求验证时，换回分享时的原短链。X 帖子能解析但配图下不来时，检查服务能否访问 `pbs.twimg.com`，必要时单独配置 `BREW_X_MEDIA_PROXY` 并重启服务。
- 不要手动修改 `C:\Brew\app` 里的代码，升级时会被覆盖。

---

## 方案选型与理由

### 产品形态：只提供接口的内容节点

Brew 是从网关 home 里拆出来的。原来 home 既做编排，又背着抓取、提示词和模型调用，职责越来越杂。按“网关只编排、节点做加工”的分层，凡是要联网抓取或调大模型的能力都放进 Brew。

**为什么只做接口**
- 抓取和摘要是被调用的能力，调用方可能是网关、脚本或 AI Agent，没有必要再做一个工作台。
- Brew 用结构化 JSON 返回任务结果，原图等文件单独下载。结果怎么展示由调用方决定，换一个前端也不用改它。
- 和 BeeBox 用同一种任务接口，网关只需要一套调用、轮询和重试代码。

### 小红书抓取：移植 XHS-Downloader

| 环节 | 选择 | 理由 |
| --- | --- | --- |
| 解析核心 | 移植 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（GPL-3.0） | 链接规则、页面状态解析、原图和视频地址的取法都经过大量用户验证；按 Brew 的 HTTP 服务形态拆成小模块重写，对应关系见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) |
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

---

## 整体架构

### 分层总览

图里以小红书笔记为例。公众号和 X 也走解析、采集和读图这条路。联网写作单独检索和抓取网页，和摘要共用文本模型。

<p align="center">
  <img src="docs/assets/architecture.png" alt="Brew 整体架构：调用方经 HTTP + Bearer token 访问 /v1 接口层；同步的 resolve 直接调用小红书抓取；任务进入 SQLite 任务表，由进程内 worker 按 kind 分发给采集、读图和摘要；采集经小红书抓取层下载原图到本地文件，读图和摘要经模型客户端调用 opencode go 网关；右侧列出存储、可靠性和安全" width="100%">
</p>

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

---

## 已知限制

- **平台**：支持公众号文章、X 帖子和小红书（含 rednote.com）。只处理单条链接，主页、合集、搜索链接直接拒绝。
- **依赖非公开页面**：解析依赖小红书网页里的页面状态，平台改版可能导致失效；登录墙和安全验证页只尝试一轮游客 cookie，仍被拦就报 `VIDEO_LOGIN_REQUIRED`，需要手动上传 cookie。
- **视频**：除实况图里的短视频外，只返回可用的直链，不下载、不转写。实测时长只针对上面 3 条小红书直链。
- **联网写作**：只抓取能直连的公网 HTML 页面，重定向时逐跳检查地址。去重后可用网页少于 3 篇就报 `ESSAY_NOT_ENOUGH_SOURCES`。引用编号能和抓到的网页对上，文中的说法还要自己核实。
- **评论**：不取评论。
- **模型**：只支持 opencode go 网关的 OpenAI 兼容接口；读图模型必须支持图片输入。
- **队列**：单 worker，一次只跑一个任务，没有优先级。
- **用户**：支持全权令牌和可选的受限业务令牌，不区分用户或隔离各自的数据。请勿直接向公网开放。
- **部署**：服务化部署只支持 Windows；macOS、Linux 可以前台运行和开发。

---

## 路线图

**近期**
- **视频直链时效**：补测 +6 小时、+24 小时的有效性，决定调用方要不要尽快取视频。

**以后**
- 更多内容平台，每个平台一套链接规则和解析器。
- 网页正文抓取，作为摘要的一种材料。

---

## 配置、接口与开发

### 环境变量

| 变量 | 说明 |
| --- | --- |
| `BREW_API_TOKEN` | 所有接口的 Bearer token；安装时自动生成 |
| `BREW_BUSINESS_TOKEN` | 可选，独立的业务令牌。允许提交、查询、重试和下载，禁止更新 Cookie、取消和删除。迁移后轮换原全权令牌，见[访问权限](docs/api.md#访问权限) |
| `BREW_DATA_DIR` | 数据目录：数据库和采集的文件 |
| `BREW_OPENCODE_API_KEY` | opencode go 的 API key，纯采集留空 |
| `BREW_SEARCH_PROVIDER` | 默认且目前只支持 `tavily`，见[搜索选型](docs/adr/0001-essay-search.md) |
| `BREW_SEARCH_API_KEY` | Tavily 搜索密钥，仅 `essay` 需要。未配置时其他任务照常使用 |
| `BREW_SUMMARY_MODEL` / `BREW_VISION_MODEL` | 摘要和写作模型 / 读图模型，默认 `deepseek-v4.1-flash` / `qwen-vl-max` |
| `BREW_RETENTION_DAYS` | 采集文件保留天数，默认 30 |
| `BREW_X_MIN_INTERVAL` | X 接口请求的最小间隔（秒），默认 6 |
| `BREW_X_API_BASE` | FxTwitter 接口根地址，默认 `https://api.fxtwitter.com` |
| `BREW_X_MEDIA_PROXY` | 仅用于下载 `pbs.twimg.com` 配图的代理 URL。留空时沿用 HTTPX 默认网络设置 |
| `BREW_X_API_HOST` | 自建实例可指定 Host，请参阅 [API 文档](docs/api.md) |
| `BREW_WECHAT_MIN_INTERVAL` | 公众号页面请求的最小间隔（秒），默认 6 |
| `BREW_XHS_MIN_INTERVAL` | 小红书页面请求的最小间隔（秒），默认 6 |

前台运行时环境变量优先。安装器生成的服务只从配置文件读取访问模式和受信来源。服务从 `secrets\settings.env` 读取其余配置，前台运行时可用 `BREW_SETTINGS_FILE` 指定配置文件。更多部署参数见 [deploy/README.md](deploy/README.md#环境变量)。

### 常用接口

| 接口 | 用途 |
| --- | --- |
| `GET /v1/health` | 服务状态、部署的 commit、文本模型可达性、读图和搜索配置、队列长度、cookie 来源 |
| `GET /v1/capabilities` | 能力清单与就绪状态。成功时从 `X-Node-Access-Mode` 响应头核对实际业务访问模式（`token`、`local` 或 `trusted_network`） |
| `POST /v1/resolve` | 同步解析小红书、公众号或 X 链接 |
| `POST /v1/jobs` | 提交 `summary` / `collect` / `read_images` / `essay` 任务 |
| `GET /v1/jobs` · `GET /v1/jobs/{id}` | 任务列表 / 任务状态 |
| `GET /v1/jobs/{id}/result` | 成功后的结果 |
| `POST /v1/jobs/{id}/cancel` · `/retry` | 取消 / 重试 |
| `GET /v1/jobs/{id}/files` | 采集到的文件，带下载地址 |
| `PUT /v1/xiaohongshu/cookies` | 手动上传 cookie，只写不读 |

请求和结果格式、错误码见[接口说明](docs/api.md)，完整契约见 [`openapi.json`](openapi.json)。修改路由或 schema 后重新生成并提交：

```powershell
uv run python scripts/export_openapi.py
```

### 测试

```powershell
uv run pytest -q
```

测试全部离线：假模型、本地小红书样例页面和假 fetcher，不需要网络和真实 key。部署测试会实际调用 `deploy/install.ps1 -DryRun`，在非 Windows 上自动跳过。

### 延伸阅读

- [docs/api.md](docs/api.md)：接口说明
- [deploy/README.md](deploy/README.md)：部署与运维
- [AGENTS.md](AGENTS.md)：开发规范与流程
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)：移植代码的来源和改动

## License

Brew 的小红书解析核心代码移植自 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（Copyright (C) JoeanAmier and contributors，GPL-3.0，上游 commit `e4fc8a61630bbe59c5002e1461302ff90eb1172b`）。由于包含 GPL-3.0 衍生代码，Brew 整体以 [GPL-3.0](LICENSE) 发布。

# brew

家里的内容节点：解析链接、采集图文、读图与摘要（见 beebox ADR-0014）。Brew 在局域网里跑 HTTP 服务，替 home 做抓取、读图和模型调用，只返回结构化 JSON。

Brew 是 DSH 系统里的内容节点。DSH 是一套自用的内容工作流：前端负责录音、素材和写作；网关 home 负责编排任务，把转写交给语音节点 [BeeBox](https://github.com/HUA1255/beebox)，把抓取、读图和摘要交给 Brew。Brew 只提供通用的 `/v1` HTTP 接口，不依赖 DSH 的其他部分，单独部署也能用。

> **免责声明**：Brew 只用于个人学习和整理自己收藏的内容。抓取小红书页面时请遵守平台的用户协议和 robots 规则，控制请求频率（默认每次页面请求至少间隔 6 秒），不要用于批量采集、转载或商业用途。由此产生的后果由使用者自负。

*English*: Brew is a self-hosted content node: it resolves Xiaohongshu (RedNote) links, collects images and live photos, reads images with a vision model, and summarizes material through an OpenAI-compatible model gateway, exposing a small authenticated `/v1` JSON API. It is a personal project, documented in Chinese, and deployed as a Windows service. Use it only for personal purposes and in compliance with the platform's terms. Licensed under GPL-3.0.

当前版本（v1）已完整实现：FastAPI 骨架、SQLite 任务表、进程内 worker、Bearer 鉴权、`/v1/health`，`kind="summary"` 摘要任务（自动判断类型或指定类型、多份材料、可选背景、兜底、模型错误码），同步的 `POST /v1/resolve`（解析小红书图文/视频链接），`kind="collect"` 采集任务（下载原图与实况视频、文件接口、保留期清理），`kind="read_images"` 读图任务（云端视觉模型逐张读出图上的文字和内容），以及 Windows 原生服务部署（WinSW + uv）。

## 环境要求

- Windows 10/11 或 Windows Server（服务化部署）
- Python 3.12（由 uv 管理，不需要手动安装）
- [uv](https://docs.astral.sh/uv/)（安装脚本用它在 `<root>\venv` 建锁定的虚拟环境）
- [Git for Windows](https://git-scm.com/download/win)（安装脚本用 `git clone` 部署应用）
- 管理员 PowerShell（安装/升级/卸载服务时）

端口、根目录、服务名与 BeeBox 分开：

| 项目 | Brew | BeeBox（不要复用） |
|---|---|---|
| 端口 | `17498` | `17494` / `17495` / `17497` |
| 服务名 | `Brew` | `BeeBox` |
| 根目录 | `C:\Brew` | `C:\BeeBox` |
| 数据 / 密钥 / 日志 | `C:\Brew\data` / `C:\Brew\secrets` / `C:\Brew\logs` | `C:\BeeBox\...` |

默认端口是 `17498`：`17496` 在部分 Windows 机器上被 IP Helper（iphlpsvc）占用，故避开它。

## 开发：前台运行

```powershell
uv sync
$env:BREW_API_TOKEN = "换成一个随机串"
$env:BREW_DATA_DIR = "C:\Brew\data"
$env:BREW_OPENCODE_API_KEY = "opencode go 的 key"
uv run python -m brew.server --host 0.0.0.0 --port 17498
```

也可以把配置写进 `settings.env`（键值对，`#` 开头为注释），用环境变量 `BREW_SETTINGS_FILE` 指向它；未设置时尝试 `%BREW_ROOT%\secrets\settings.env`。真实环境变量优先。

健康检查（所有接口都需要 Bearer）：

```powershell
curl.exe -H "Authorization: Bearer <BREW_API_TOKEN>" http://127.0.0.1:17498/v1/health
```

`/v1/health` 返回服务状态、文本模型的可达性（探测结果缓存 30 秒，成功和失败都缓存，避免轮询烧额度）、vision 模型是否配置、队列长度和 XHS cookie 来源。任何接口都不返回 token、key、cookie 内容。`/docs`、`/redoc`、`/openapi.json` 默认关闭；契约快照在仓库根目录的 `openapi.json`（每个 operation 都声明 Bearer security scheme）。

## Windows 服务部署

安装脚本是 `deploy/install.ps1`，服务定义模板是 `deploy/BrewService.xml.template`。脚本兼容 Windows PowerShell 5.1，首次安装和升级都用同一个脚本。

### 先看计划：`-DryRun`

`-DryRun` 只打印将要创建的服务、目录、端口和 settings 键，**不创建目录、不下载、不写文件、不改服务、不需要管理员**，退出码 0。缺少 uv/git 只告警；端口已被监听时也只打印 warning。可以在 Mac 上用 `pwsh` 检查：

```powershell
# Windows
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -DryRun

# macOS / Linux（pwsh），只打印计划，不要求 Windows 路径存在
pwsh -File deploy/install.ps1 -DryRun -Root 'C:\Brew' -Port 17498
```

自定义目标：

```powershell
.\deploy\install.ps1 -DryRun -Root D:\Brew -Port 18000 -ServiceName BrewDev -BindAddress 127.0.0.1
```

DryRun 不会打印 `BREW_API_TOKEN` / `BREW_OPENCODE_API_KEY` 的值，只会说明是「保留」还是「安装时生成」。

### 首次安装

从仓库目录以管理员身份运行：

```powershell
$env:BREW_OPENCODE_API_KEY = "opencode go 的 key"   # 也可以提前写进 settings 文件
.\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -VisionModel deepseek-v4.1-flash
```

可选参数：

- `-Tag v1.0.0`：检出指定 tag；不传时全新克隆留在远端默认分支，已有 checkout 更新到 `origin/HEAD`。
- `-Root` / `-Port` / `-BindAddress` / `-ServiceName`：默认 `C:\Brew` / `17498` / `0.0.0.0` / `Brew`。
- `-SettingsPath`：默认 `<root>\secrets\settings.env`。
- `-SummaryModel` / `-VisionModel` / `-OpencodeBase`：摘要/类型判断模型、读图模型、模型网关地址，默认 `deepseek-v4.1-flash` / `qwen-vl-max` / `https://opencode.ai`。视觉模型必须支持图片输入。
- `-RetentionDays` / `-XhsMinInterval`：数据保留天数和小红书请求最小间隔（秒），默认 `30` / `6.0`。
- `-WinSwSource`：用本地的 WinSW-x64.exe（2.12.0）代替下载；下载会校验 SHA256。
- `-HealthTimeoutSeconds`：启动后等待 `/v1/health` 的秒数，默认 180。
- `-Force`：允许替换不是 git checkout 的 `<root>\app` 目录。

模型、网关、保留期和间隔的优先级：**命令行参数 > 已有 `settings.env` > 内置默认值**。升级时不传这些参数就保留文件里的现有值；`-DryRun` 会打印最终将写入的值。

安装脚本按顺序做这些事：

1. 预检 uv、git、管理员权限、`-AppSource` 与根目录是否安全（不装到盘根、源目录和安装目录不互相嵌套），并对 BeeBox 的端口/根目录/服务名给出冲突告警；端口已被其他进程监听且没有同名服务时，安装前直接报错并提示换 `-Port`（DryRun 只告警）。
2. 创建固定布局 `C:\Brew\{app,venv,data,secrets,logs}`。
3. 停止并移除旧的 `Brew` 服务（如果存在）。
4. `git clone` / 更新 `<root>\app`，需要时检出 `-Tag`。
5. 在 `<root>\app` 里以 `UV_PROJECT_ENVIRONMENT=<root>\venv` 运行 `uv sync --frozen`，解释器为 `<root>\venv\Scripts\python.exe`。
6. 读取/合并 `secrets\settings.env`：已有的 `BREW_API_TOKEN`、`BREW_OPENCODE_API_KEY` 和其他自定义键保留；模型、网关、保留期和间隔按参数 > 文件 > 默认值取值；没有 token 时生成随机 token。文件以 UTF-8 无 BOM 写入。
7. 把 `secrets` 目录 ACL 收紧到 SYSTEM + Administrators。
8. 渲染 `secrets\winsw\BrewService.xml`（服务 `Brew`、自动启动、崩溃 5 秒后重启、日志轮转）：服务环境变量只注入 `BREW_SETTINGS_FILE`（指向 `<root>\secrets\settings.env`）和 `PYTHONUTF8`/`PYTHONIOENCODING`；token、模型 key 只存在于 settings 文件，XML 里没有第二份副本。从固定地址下载 WinSW 2.12.0 并校验 SHA256（或用 `-WinSwSource`）。
9. 注册并启动服务，然后用 Bearer token 轮询 `/v1/health`，直到 200 或超时。

### 升级

重新运行 `install.ps1`（管理员）：

```powershell
.\deploy\install.ps1 -Tag v0.2.0
```

脚本会停服务、更新 checkout、重新 `uv sync --frozen`、保留现有 token/key 和模型配置、刷新 `BREW_GIT_COMMIT`、重启服务并做健康检查。不传 `-Tag` 时更新到远端默认分支。

### 卸载

```powershell
& C:\Brew\secrets\winsw\BrewService.exe stop
& C:\Brew\secrets\winsw\BrewService.exe uninstall
Remove-Item C:\Brew -Recurse -Force   # 连同 data / logs / secrets 一起删除
```

### 服务管理与日志

```powershell
& C:\Brew\secrets\winsw\BrewService.exe status
& C:\Brew\secrets\winsw\BrewService.exe restart
```

- 应用日志：`C:\Brew\logs\brew-server.log`，UTF-8，10 MiB 轮转、保留 5 份。
- WinSW 包装日志（应用配置日志之前的 stdout/stderr 和 wrapper 输出）：同一目录下的 `BrewService.out.log`、`BrewService.err.log`、`BrewService.wrapper.log`，按大小轮转、保留 8 份。
- 服务启动失败时，先看 `BrewService.err.log` / `BrewService.wrapper.log`，再看 `brew-server.log`。

## 凭证与 secret 文件

| 文件 | 内容 | 生效方式 |
|---|---|---|
| `C:\Brew\secrets\settings.env` | `BREW_API_TOKEN`、`BREW_OPENCODE_API_KEY`、模型与路径配置 | 改后重启服务 |
| `C:\Brew\secrets\xiaohongshu-cookies.txt` | 小红书 cookie（游客自动获取或手动上传） | 每次请求按 mtime 热加载，不用重启 |

- `settings.env` 是给进程用的环境配置，不是 cookie 仓库；cookie 单独放 `xiaohongshu-cookies.txt`，避免更新 cookie 需要重启。
- 两个文件都在 `secrets` 下，ACL 只允许 SYSTEM 和 Administrators。
- 所有凭证接口只写不读：任何 HTTP 响应、日志、错误、OpenAPI 或文件元数据都不会返回 token、模型 key、cookie 内容。`/v1/health` 最多报告 cookie 来源（`absent|guest|uploaded`）。
- `secrets\winsw\BrewService.xml` 只含非机密路径：它把 `BREW_SETTINGS_FILE` 指向 `secrets\settings.env`，自身不含 token 或模型 key；token/key 的唯一副本在 settings 文件里。

## 环境变量

真实环境变量优先；未设置时从 `BREW_SETTINGS_FILE` 或 `%BREW_ROOT%\secrets\settings.env` 读取。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BREW_API_TOKEN` | 必填 | 所有接口的 Bearer token；安装时自动生成 |
| `BREW_DATA_DIR` | 必填 | 数据目录（SQLite 等） |
| `BREW_OPENCODE_API_KEY` | 必填 | opencode go API key；首次安装前必须准备好 |
| `BREW_SECRETS_DIR` | `<BREW_DATA_DIR>/../secrets` | 密钥目录 |
| `BREW_DB_PATH` | `<BREW_DATA_DIR>/brew.db` | SQLite 路径 |
| `BREW_COOKIE_FILE` | `<BREW_SECRETS_DIR>/xiaohongshu-cookies.txt` | 小红书 cookie 文件（与 settings.env 分开） |
| `BREW_OPENCODE_BASE` | `https://opencode.ai` | opencode go 网关地址 |
| `BREW_SUMMARY_MODEL` | `deepseek-v4.1-flash` | 摘要/类型判断模型 |
| `BREW_VISION_MODEL` | `qwen-vl-max` | 读图模型（网关需支持视觉） |
| `BREW_HTTP_TIMEOUT` | `120` | 模型调用超时（秒） |
| `BREW_RETENTION_DAYS` | `30` | 采集文件保留天数 |
| `BREW_XHS_MIN_INTERVAL` | `6.0` | 小红书页面请求之间的最小间隔（秒） |
| `BREW_RETENTION_INTERVAL` | `3600` | 过期文件清理任务间隔（秒）；启动时也会先清理一次 |
| `BREW_HOST` / `BREW_PORT` | `0.0.0.0` / `17498` | 监听地址和端口（安装时由参数写入） |
| `BREW_GIT_COMMIT` | 空 | 部署的 commit，供 health 返回（安装时写入） |
| `BREW_LOG_DIR` | `<BREW_DATA_DIR>/../logs` | 日志目录 |
| `BREW_SETTINGS_FILE` | 空 | 额外的 `KEY=VALUE` 配置文件 |
| `BREW_ROOT` | 空 | 部署根目录，用于找 `secrets/settings.env` |

## 测试

```powershell
uv run pytest -q
```

测试全部离线（`httpx.MockTransport` 假模型、本地小红书样例页面和假 fetcher），不需要网络和真实 key。部署测试会实际调用 `deploy/install.ps1 -DryRun`，断言退出码、计划输出，以及临时根目录没有被创建（调用 PowerShell 的测试在非 Windows 自动 skip；模板校验照常运行）。改动 HTTP 接口后重新生成契约快照：

```powershell
uv run python scripts/export_openapi.py
```

## API 摘要

- `GET /v1/health`：服务就绪、模型可达性、队列。
- `POST /v1/jobs`：提交任务，返回 `201` 和任务对象。
- `GET /v1/jobs`：列表，支持 `status`、`kind`、`limit`、`offset`。
- `GET /v1/jobs/{id}`：任务状态（`queued` / `running` / `succeeded` / `failed` / `cancelled`）。
- `GET /v1/jobs/{id}/result`：成功后的结果；未成功返回 `409`。
- `POST /v1/jobs/{id}/cancel`：取消排队中或运行中的任务，返回 `200` 和 `cancelled` 任务；其他状态返回 `409`。
- `POST /v1/jobs/{id}/retry`：重试失败且 `retryable=true` 的任务，复用同一任务 id，返回 `200` 和 `queued` 任务；其他状态返回 `409`。
- `DELETE /v1/jobs/{id}`：删除已结束的任务，返回 `204`；活动任务返回 `409`。
- `POST /v1/resolve`：同步解析一个小红书链接，返回笔记元数据和视频地址。

摘要请求：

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

## 致谢与许可

Brew 的小红书解析核心代码移植自 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（Copyright (C) JoeanAmier and contributors，GPL-3.0，上游 commit `e4fc8a61630bbe59c5002e1461302ff90eb1172b`）。移植文件、修改内容和上游对应关系见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

由于包含 GPL-3.0 衍生代码，Brew 整体以 GNU General Public License v3.0 发布，完整许可证见 [LICENSE](LICENSE)。

## 日志

服务写 `<BREW_LOG_DIR>/brew-server.log`，UTF-8，按 10 MiB 轮转、保留 5 份。

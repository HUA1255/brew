<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" width="100%" alt="Brew：自己部署的内容节点，链接和材料进去，成稿出来">
</picture>

# Brew

[English](README.en.md) · [快速上手](#快速上手) · [架构](#架构) · [接口说明](docs/api.md) · [部署与运维](deploy/README.md)

Brew 是一个自己部署的内容节点。给它小红书、公众号或 X 的链接，它取回正文和原图，读出图上的文字，写成摘要。给它一个题目，它会联网查资料，写一篇带出处的中文短文。

它在 Windows 上作为系统服务运行，不需要 GPU，只提供 HTTP 接口，结果是结构化 JSON。

> **免责声明**：Brew 只用于个人学习和整理自己收藏的内容。请遵守各平台的用户协议和 robots 规则，不要用于批量采集、转载或商业用途。页面请求默认至少间隔 6 秒。X 链接默认交给第三方 FxTwitter 解析，普通帖子可能改用 X 官方嵌入接口。由此产生的后果由使用者自负。

## 能做什么

| 任务 | 交进来 | 拿回去 | 需要的密钥 | 版本 |
| --- | --- | --- | --- | --- |
| **采集** | 小红书笔记 | 正文、作者、话题、互动数、无水印原图、实况视频 | `main` 不需要 | v1.0.0 起 |
| **采集** | 公众号文章、X 帖子 | Markdown 正文、按顺序排好的图片 | 不需要 | `main` |
| **读图** | 采集到的图片 | 图上的文字和画面描述 | 模型 | v1.0.0 起，HEIC 转换在 `main` |
| **摘要** | 转写稿、正文、图上文字，可以混合提交 | 按会议、课程、视频等类型整理的 Markdown | 模型 | v1.0.0 起 |
| **联网写作** | 题目，可以不填 | 带编号引用和参考文献的中文短文 | 模型、搜索 | `main` |

- 遇到视频，Brew 给出下载地址，不下载也不转写。可以把地址交给 [BeeBox](https://github.com/HUA1255/beebox)，再把转写稿交回来做摘要。
- 一张图读取失败，其他图照常返回。
- 任务存在 SQLite 里，服务重启后自动继续。

**实测**：30 条真实小红书笔记（图文、视频各 15 条）全部解析成功。一条 9 图笔记一次取回全部原图。解析出的视频地址经 BeeBox 转写成功，1 小时 19 分后抽查 3 条仍然有效。

## 快速上手

**需要准备**

- Windows 10/11 或 Windows Server、Git for Windows、[uv](https://docs.astral.sh/uv/)
- 读图、摘要和写作：[opencode go](https://opencode.ai) 的 API key
- 联网写作：再加一个 Tavily 的搜索 key，见[启用联网写作](deploy/README.md#启用联网写作)

**1. 安装**

克隆仓库，在根目录用管理员 PowerShell 执行：

```powershell
# 在 main 上纯采集时省略下一行
$env:BREW_OPENCODE_API_KEY = "<opencode go 的 key>"
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag v1.0.0
```

命令安装的是 `v1.0.0`。要用公众号、X、联网写作和免密钥采集，在 `main` 分支运行，并去掉 `-Tag v1.0.0`。

**2. 读取令牌，检查服务**

安装时会生成随机令牌，所有接口都要带上它。

```powershell
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

**3. 采集一条笔记**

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

其他任务的写法见[接口说明](docs/api.md)。升级、卸载、凭证和日志见[部署与运维](deploy/README.md)。

## 让 AI Agent 帮你部署

在目标 Windows 机器上打开 Claude Code、Codex 等编程 Agent，把这段话发给它。它会按[部署步骤](docs/agent-deploy.md)逐步检查。

```text
请在这台 Windows 机器上部署 Brew（https://github.com/HUA1255/brew）。
先完整阅读仓库的 docs/agent-deploy.md 和 deploy/README.md，再按步骤执行。
规则：
1. 需要管理员权限、会注册或修改系统服务的步骤，先说明要做什么，等我确认后再执行。
2. 每一步都用指南里的检查方法确认结果，失败时先看日志定位原因，不要跳过或绕过检查。
3. 不要打印、记录或提交 token、模型 key、搜索 key 和任何 cookie。
4. 模型和搜索的 key 由我自己设置到环境变量或 settings.env 里，不要向我索要明文。
5. 完成后告诉我：安装的版本、服务状态、/v1/health 的结果，以及测试任务的结果。
```

## 架构

[![Brew 架构：接口接收链接和材料，任务队列依次执行采集、读图、摘要和联网写作，结果与文件存在本机](docs/assets/architecture.png)](docs/assets/architecture.svg)

所有任务共用一套提交、查询和取结果的接口，写法和 BeeBox 一致。选型理由和任务流程见[设计说明](docs/design.md)。

Brew 可以单独使用，也是 DSH 个人内容工作流的一部分：

[![DSH 系统全景：Beer 把录音和链接交给 Home，Home 分派给 BeeBox 和 Brew，再把成果交回 Beer](docs/assets/system.png)](docs/assets/system.svg)

写作工作台 [Beer](https://github.com/HUA1255/beer-platform) 提交材料，任务网关 [Home](https://github.com/HUA1255/dsh-home) 分派任务，[BeeBox](https://github.com/HUA1255/beebox) 负责转写，Brew 负责采集、读图、摘要和写作。

## 已知限制

- 只处理单条链接，不支持主页、合集和搜索页，不取评论。
- 小红书、公众号和 X 改版后，采集可能失效。小红书要求登录时，需要手动上传 cookie。
- 联网写作只读取能直连的公开网页，可用网页少于 3 篇就会失败。引用编号会核对，文中的说法请自己核实。
- 一次只运行一个任务，没有优先级。
- 模型只支持 opencode go 网关的 OpenAI 兼容接口。
- 所有调用方共用一份数据，不要向公网开放。
- 服务安装只支持 Windows。macOS 和 Linux 可以前台运行。

完整说明见[设计说明](docs/design.md#已知限制)。

## 开发

前台运行：

```powershell
uv sync
$env:BREW_API_TOKEN = "换成一个随机串"
$env:BREW_DATA_DIR = "C:\Brew\data"
# 纯采集省略下一行
$env:BREW_OPENCODE_API_KEY = "<opencode go 的 key>"
uv run python -m brew.server --host 127.0.0.1 --port 17498
```

测试全部离线，不需要网络和密钥：

```powershell
uv run pytest -q
```

[配置与接口](docs/configuration.md) · [设计说明](docs/design.md) · [开发规范](AGENTS.md) · [第三方声明](THIRD_PARTY_NOTICES.md)

## 许可

Brew 的小红书解析核心代码移植自 [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader)（Copyright (C) JoeanAmier and contributors，GPL-3.0，上游 commit `e4fc8a61630bbe59c5002e1461302ff90eb1172b`）。由于包含 GPL-3.0 衍生代码，Brew 整体以 [GPL-3.0](LICENSE) 发布。

# Brew 部署与运维

本文是 Brew 在 Windows 上的完整部署说明：环境要求、前台运行、服务安装、升级、卸载、凭证文件、环境变量和日志。快速上手和整体介绍见仓库根目录的 [README](../README.md)。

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

## 纯采集与可选模型

使用当前分支的安装脚本和服务代码，纯采集无需设置 `BREW_OPENCODE_API_KEY`。安装时会保留已有密钥，缺少时仍会读取同名环境变量。未配置密钥时，健康检查不会请求模型，解析、采集和下载原图照常可用。

已有密钥时，省略模型名会采用默认值。要单独关闭文本模型或视觉模型，可在设置文件里写 `BREW_SUMMARY_MODEL=` 或 `BREW_VISION_MODEL=` 并重启。升级时保留这些空值。关闭文本模型也会关闭联网写作。旧版本仍要求密钥，回退前请核对配置。

## 开发：前台运行

```powershell
uv sync
$env:BREW_API_TOKEN = "换成一个随机串"
$env:BREW_DATA_DIR = "C:\Brew\data"
# 纯采集省略下一行
$env:BREW_OPENCODE_API_KEY = "opencode go 的 key"
uv run python -m brew.server --host 0.0.0.0 --port 17498
```

也可以把配置写进 `settings.env`（键值对，`#` 开头为注释），用环境变量 `BREW_SETTINGS_FILE` 指向它；未设置时尝试 `%BREW_ROOT%\secrets\settings.env`。真实环境变量优先。

健康检查（默认所有接口都需要 Bearer）：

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

预演只显示已知的非敏感设置值。令牌、密钥、代理地址和自定义设置的值不会打印。网关地址中有用户信息、查询串或片段时也会隐藏。

### 业务访问模式

新装和未配置模式的旧版都使用 `token`。三种模式都保留全权令牌，安装器使用它做健康检查。业务访问的权限范围见[访问权限](../docs/api.md#访问权限)。

| `-AccessMode` | 允许的业务来源 | 业务令牌 |
|---|---|---|
| `token` | 能连接服务的客户端 | 必须使用有效令牌 |
| `local` | 只在回环 IP 上监听，也只接受回环连接 | 可省略 |
| `trusted_network` | 由 `-TrustedIp` 指定的单一对端 IP | 可省略 |

`local` 须明确配置回环监听地址，如 `-BindAddress 127.0.0.1`。受信对端应使用稳定的 IPv4 或 IPv6 单播地址。禁止网段、通配、主机名、回环、链路本地、带作用域或映射的 IPv6 地址。未配置有效来源会拒绝启动。任何模式下，业务令牌为空或与全权令牌相同都属于配置错误。不用业务令牌时省略该键。

**使用来源授权前**，在隔离环境预演并核对以下条件。

1. 只允许直接连接。服务关闭 [Uvicorn 代理头](https://uvicorn.dev/settings/#http)解析。受信机器或本地代理转发的流量会被识别为代理本身，不能通过代理、端口映射或转发器扩大访问范围。
2. 手动核对防火墙规则、所有活动网络配置文件和 IPv4、IPv6 入口，只放行指定来源。安装器不修改防火墙。来源授权信任整台机器上的进程，无法识别具体应用，也不提供传输加密。无法隔离时保留 Token 并使用受保护的传输通道。
3. 确认指定来源能提交、查询与下载，不能匿名修改 Cookie、取消或删除。另一台主机应无法访问。切换前轮换曾提供给业务调用方的全权令牌。
4. 记录模式、验证时间及结果。网络或地址发生变化时先停用来源授权。用 `-AccessMode token` 回退并验证带令牌的旧客户端。原来源地址留在配置中，回退后不起授权作用。再次启用前重新核对。

### 首次安装

从仓库目录以管理员身份运行：

```powershell
# 纯采集省略下一行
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

访问模式、受信来源、监听地址、端口、模型、网关、保留期和间隔的优先级：**命令行参数 > 已有 `settings.env` > 内置默认值**。升级时不传这些参数就保留文件里的现有值；`-DryRun` 不打印受信来源和令牌值。

安装器在停止旧服务前核对监听地址。Windows 上的非回环具体地址必须仍是本机可用的单播地址。地址失效或无法确认时，请先核实网络配置，再显式指定新的 `-BindAddress`。预演不请求健康接口，非 Windows 平台预演无法核对地址归属。

写回时，未修改的设置沿用原始赋值行，包括引号、引号内的空白和自定义项。相同键重复时以最后一项为准。

`settings.env` 请使用无 BOM 的 UTF-8，换行用 CRLF 或 LF。文件开头有 BOM 或含特殊分隔符时，预检会在停服前退出。运行端可能没识别带 BOM 的首个键，也可能把特殊分隔符后的内容当成独立配置。请先核对首行、重复键、访问模式和受信来源，确认要保留的值后再调整文件格式，重新运行 `-DryRun` 检查计划。

安装器只支持固定目录布局。已有根目录、数据、密钥或日志目录与目标布局冲突时，预检在停止服务前退出。请核对根目录参数与配置文件，自定义布局请使用手动部署。

预检后若配置文件被创建、修改或删除，写入时会中止安装，保留当前文件状态。此时旧服务可能已停止，请核对改动后重新运行安装器。

安装脚本按顺序做这些事：

1. 预检 uv、git、管理员权限、`-AppSource` 与根目录是否安全（不装到盘根、源目录和安装目录不互相嵌套），并对 BeeBox 的端口/根目录/服务名给出冲突告警；端口已被其他进程监听且没有同名服务时，安装前直接报错并提示换 `-Port`（DryRun 只告警）。
2. 创建固定布局 `C:\Brew\{app,venv,data,secrets,logs}`。
3. 停止并移除旧的 `Brew` 服务（如果存在）。
4. `git clone` / 更新 `<root>\app`，需要时检出 `-Tag`。
5. 在 `<root>\app` 里以 `UV_PROJECT_ENVIRONMENT=<root>\venv` 运行 `uv sync --frozen`，解释器为 `<root>\venv\Scripts\python.exe`。
6. 合并预检时读取的 `secrets\settings.env`：已有的 `BREW_API_TOKEN`、`BREW_OPENCODE_API_KEY` 和其他自定义键保留；模型、网关、保留期和间隔按参数 > 文件 > 默认值取值；没有 token 时生成随机 token。文件以 UTF-8 无 BOM 写入。
7. 把 `secrets` 目录 ACL 收紧到 SYSTEM + Administrators。
8. 渲染 `secrets\winsw\BrewService.xml`（服务 `Brew`、自动启动、崩溃 5 秒后重启、日志轮转）：服务环境变量注入 `BREW_MANAGED_SERVICE=1`、`BREW_SETTINGS_FILE`（指向 `<root>\secrets\settings.env`）和 `PYTHONUTF8`/`PYTHONIOENCODING`；token、模型 key 只存在于 settings 文件，XML 里没有第二份副本。从固定地址下载 WinSW 2.12.0 并校验 SHA256（或用 `-WinSwSource`）。
9. 注册并启动服务，然后用 Bearer token 轮询 `/v1/health`，直到 200 或超时。健康检查直接连接本机 IP，通配地址或 `localhost` 使用回环 IP。每次检查都先确认服务正在运行，并核对已建立连接的服务端进程属于本次安装的 WinSW 服务，再在同一连接上发送令牌。无法确认时不发送令牌，不走代理，不跟随重定向。超时后请检查服务状态、监听地址与端口，以及系统是否能查询 TCP 连接和进程归属。

### 启用联网写作

在服务的 `secrets\settings.env` 设置 `BREW_SEARCH_PROVIDER=tavily` 和 `BREW_SEARCH_API_KEY`，重启服务。安装和升级优先保留已有值，空缺时读取同名环境变量。不要将密钥放在命令参数或提交记录中。

检查 `GET /v1/health` 的 `search.configured` 和 `search.provider`。此处只检查配置，不验证凭证或消耗搜索额度。搜索服务需要 HTTPS 出站，候选网页需要直连公网和 DNS 解析。提交一次 `essay` 后点开引用，检查网页是否支持文中论述。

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
- `secrets\winsw\BrewService.xml` 只含非机密配置：它把 `BREW_SETTINGS_FILE` 指向 `secrets\settings.env`，自身不含 token 或模型 key；token/key 的唯一副本在 settings 文件里。

## 环境变量

安装器生成的服务通过 `BREW_MANAGED_SERVICE=1` 固定访问策略。`BREW_ACCESS_MODE` 和 `BREW_TRUSTED_IP` 只从配置文件读取，回退到 Token 后不会继承系统环境里的免密设置。旧版服务需要重新运行安装器以更新服务定义。

前台运行及服务的其他设置仍然以真实环境变量为先，未设置时从 `BREW_SETTINGS_FILE` 或 `%BREW_ROOT%\secrets\settings.env` 读取。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BREW_API_TOKEN` | 必填 | 所有接口的 Bearer token；安装时自动生成 |
| `BREW_ACCESS_MODE` | `token` | 可选 `local`、`trusted_network`，见[业务访问模式](#业务访问模式) |
| `BREW_TRUSTED_IP` | 未设置 | `trusted_network` 必须指定一个直连对端 IP |
| `BREW_BUSINESS_TOKEN` | 未设置 | 可选的[受限业务令牌](../docs/api.md#访问权限)。不用时省略此项，沿用原全权令牌。显式留空或与全权令牌相同会拒绝启动。 |
| `BREW_DATA_DIR` | 必填 | 数据目录（SQLite 等） |
| `BREW_OPENCODE_API_KEY` | 空 | 读图、摘要、联网写作需要 |
| `BREW_SEARCH_PROVIDER` | `tavily` | 文章检索服务，目前只支持 Tavily |
| `BREW_SEARCH_API_KEY` | 空 | 仅联网写作需要，预演不显示密钥 |
| `BREW_SECRETS_DIR` | `<BREW_DATA_DIR>/../secrets` | 密钥目录 |
| `BREW_DB_PATH` | `<BREW_DATA_DIR>/brew.db` | SQLite 路径 |
| `BREW_COOKIE_FILE` | `<BREW_SECRETS_DIR>/xiaohongshu-cookies.txt` | 小红书 cookie 文件（与 settings.env 分开） |
| `BREW_OPENCODE_BASE` | `https://opencode.ai` | opencode go 网关地址 |
| `BREW_SUMMARY_MODEL` | `deepseek-v4.1-flash` | 摘要/类型判断模型 |
| `BREW_VISION_MODEL` | `qwen-vl-max` | 读图模型（网关需支持视觉） |
| `BREW_HTTP_TIMEOUT` | `120` | 模型调用超时（秒） |
| `BREW_X_MEDIA_PROXY` | 空 | 当服务无法直连 `pbs.twimg.com` 时，在 `settings.env` 填写服务账户可访问的 HTTP 代理 URL 并重启服务。仅影响 X 配图下载，留空沿用 HTTPX 默认设置 |
| `BREW_RETENTION_DAYS` | `30` | 采集文件保留天数 |
| `BREW_XHS_MIN_INTERVAL` | `6.0` | 小红书页面请求之间的最小间隔（秒） |
| `BREW_RETENTION_INTERVAL` | `3600` | 过期文件清理任务间隔（秒）；启动时也会先清理一次 |
| `BREW_HOST` / `BREW_PORT` | `0.0.0.0` / `17498` | 监听地址和端口，升级时不传参数则保留。监听地址用 IP 字面量，非 Local 模式也接受 localhost |
| `BREW_GIT_COMMIT` | 空 | 部署的 commit，供 health 返回（安装时写入） |
| `BREW_LOG_DIR` | `<BREW_DATA_DIR>/../logs` | 日志目录 |
| `BREW_SETTINGS_FILE` | 空 | 额外的 `KEY=VALUE` 配置文件 |
| `BREW_ROOT` | 空 | 部署根目录，用于找 `secrets/settings.env` |

## 日志

`python -m brew.server` 关闭 Uvicorn 的逐请求访问日志，避免记录 URL 中的查询参数。启动、错误和应用日志仍会输出。自行配置反向代理时也应避免记录查询参数。

服务写 `<BREW_LOG_DIR>/brew-server.log`，UTF-8，按 10 MiB 轮转、保留 5 份。

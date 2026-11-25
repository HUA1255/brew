# brew

家里的内容节点：解析链接、采集图文、读图与摘要（见 beebox ADR-0014）。Brew 在局域网里跑 HTTP 服务，替 home 做抓取、读图和模型调用，只返回结构化 JSON。

当前版本（v1，ticket #4/#5）包含：FastAPI 骨架、SQLite 任务表、进程内 worker、Bearer 鉴权、`/v1/health`，以及 `kind="summary"` 任务（自动判断类型或指定类型、多份材料、可选背景、兜底、模型错误码）。

## 环境要求

- Windows（服务化部署见后续 ticket）
- Python 3.12（uv 管理）
- [uv](https://docs.astral.sh/uv/)

## 安装与运行

```powershell
uv sync
$env:BREW_API_TOKEN = "换成一个随机串"
$env:BREW_DATA_DIR = "C:\Brew\data"
$env:BREW_OPENCODE_API_KEY = "opencode go 的 key"
uv run python -m brew.server --host 0.0.0.0 --port 17496
```

也可以把配置写进 `settings.env`（键值对，`#` 开头为注释），用环境变量 `BREW_SETTINGS_FILE` 指向它；未设置时尝试 `%BREW_ROOT%\secrets\settings.env`。真实环境变量优先。

健康检查（所有接口都需要 Bearer）：

```powershell
curl.exe -H "Authorization: Bearer $env:BREW_API_TOKEN" http://127.0.0.1:17496/v1/health
```

`/v1/health` 返回服务状态、文本模型的实时可达性（一次很小的探测）、vision 模型是否配置、队列长度和 XHS cookie 来源。任何接口都不返回 token、key、cookie 内容。`/docs`、`/redoc`、`/openapi.json` 默认关闭；契约快照在仓库根目录的 `openapi.json`。

## 测试

```powershell
uv run pytest -q
```

测试全部离线（`httpx.MockTransport` 假模型），不需要网络和真实 key。改动 HTTP 接口后重新生成契约快照：

```powershell
uv run python scripts/export_openapi.py
```

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BREW_API_TOKEN` | 必填 | 所有接口的 Bearer token |
| `BREW_DATA_DIR` | 必填 | 数据目录（SQLite 等） |
| `BREW_OPENCODE_API_KEY` | 必填 | opencode go API key |
| `BREW_SECRETS_DIR` | `<BREW_DATA_DIR>/../secrets` | 密钥目录 |
| `BREW_DB_PATH` | `<BREW_DATA_DIR>/brew.db` | SQLite 路径 |
| `BREW_COOKIE_FILE` | `<BREW_SECRETS_DIR>/xiaohongshu-cookies.txt` | 小红书 cookie 文件 |
| `BREW_OPENCODE_BASE` | `https://opencode.ai` | opencode go 网关地址 |
| `BREW_SUMMARY_MODEL` | `deepseek-v4.1-flash` | 摘要/类型判断模型 |
| `BREW_VISION_MODEL` | `qwen-vl-max` | 读图模型（网关需支持视觉） |
| `BREW_HTTP_TIMEOUT` | `120` | 模型调用超时（秒） |
| `BREW_RETENTION_DAYS` | `30` | 文件保留天数（后续 ticket 使用） |
| `BREW_XHS_MIN_INTERVAL` | `6.0` | 小红书页面请求最小间隔（秒，后续使用） |
| `BREW_RETENTION_INTERVAL` | `3600` | 清理任务间隔（秒，后续使用） |
| `BREW_HOST` / `BREW_PORT` | `0.0.0.0` / `17496` | 监听地址和端口 |
| `BREW_GIT_COMMIT` | 空 | 部署的 commit，供 health 返回 |
| `BREW_LOG_DIR` | `<BREW_DATA_DIR>/../logs` | 日志目录 |
| `BREW_SETTINGS_FILE` | 空 | 额外的 `KEY=VALUE` 配置文件 |
| `BREW_ROOT` | 空 | 部署根目录，用于找 `secrets/settings.env` |

## API 摘要

- `GET /v1/health`：服务就绪、模型可达性、队列。
- `POST /v1/jobs`：提交任务，返回 `201` 和任务对象。
- `GET /v1/jobs`：列表，支持 `status`、`kind`、`limit`、`offset`。
- `GET /v1/jobs/{id}`：任务状态（`queued` / `running` / `succeeded` / `failed` / `cancelled`）。
- `GET /v1/jobs/{id}/result`：成功后的结果；未成功返回 `409`。
- `POST /v1/jobs/{id}/cancel`：取消排队中或运行中的任务，返回 `200` 和 `cancelled` 任务；其他状态返回 `409`。
- `POST /v1/jobs/{id}/retry`：重试失败且 `retryable=true` 的任务，复用同一任务 id，返回 `200` 和 `queued` 任务；其他状态返回 `409`。
- `DELETE /v1/jobs/{id}`：删除已结束的任务，返回 `204`；活动任务返回 `409`。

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

## 日志

服务写 `<BREW_LOG_DIR>/brew-server.log`，UTF-8，按 10 MiB 轮转、保留 5 份。

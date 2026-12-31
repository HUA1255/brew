# Brew 配置与接口

[← 返回 README](../README.md) · [English](configuration.en.md)

## 环境变量

| 变量 | 说明 |
| --- | --- |
| `BREW_API_TOKEN` | 所有接口的 Bearer token；安装时自动生成 |
| `BREW_BUSINESS_TOKEN` | 可选，独立的业务令牌。允许提交、查询、重试和下载，禁止更新 Cookie、取消和删除。迁移后轮换原全权令牌，见[访问权限](api.md#访问权限) |
| `BREW_DATA_DIR` | 数据目录：数据库和采集的文件 |
| `BREW_OPENCODE_API_KEY` | opencode go 的 API key，纯采集留空 |
| `BREW_SEARCH_PROVIDER` | 默认且目前只支持 `tavily`，见[搜索选型](adr/0001-essay-search.md) |
| `BREW_SEARCH_API_KEY` | Tavily 搜索密钥，仅 `essay` 需要。未配置时其他任务照常使用 |
| `BREW_SUMMARY_MODEL` / `BREW_VISION_MODEL` | 摘要和写作模型 / 读图模型，默认 `deepseek-v4.1-flash` / `qwen-vl-max` |
| `BREW_RETENTION_DAYS` | 采集文件保留天数，默认 30 |
| `BREW_X_MIN_INTERVAL` | X 接口请求的最小间隔（秒），默认 6 |
| `BREW_X_API_BASE` | FxTwitter 接口根地址，默认 `https://api.fxtwitter.com` |
| `BREW_X_MEDIA_PROXY` | 仅用于下载 `pbs.twimg.com` 配图的代理 URL。留空时沿用 HTTPX 默认网络设置 |
| `BREW_X_API_HOST` | 自建实例可指定 Host，请参阅 [API 文档](api.md) |
| `BREW_WECHAT_MIN_INTERVAL` | 公众号页面请求的最小间隔（秒），默认 6 |
| `BREW_XHS_MIN_INTERVAL` | 小红书页面请求的最小间隔（秒），默认 6 |

前台运行时环境变量优先。安装器生成的服务只从配置文件读取访问模式和受信来源。服务从 `secrets\settings.env` 读取其余配置，前台运行时可用 `BREW_SETTINGS_FILE` 指定配置文件。更多部署参数见 [deploy/README.md](../deploy/README.md#环境变量)。

## 常用接口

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

请求和结果格式、错误码见[接口说明](api.md)，完整契约见 [`openapi.json`](../openapi.json)。修改路由或 schema 后重新生成并提交：

```powershell
uv run python scripts/export_openapi.py
```

## 测试

```powershell
uv run pytest -q
```

测试全部离线：假模型、本地小红书样例页面和假 fetcher，不需要网络和真实 key。部署测试会实际调用 `deploy/install.ps1 -DryRun`，在非 Windows 上自动跳过。

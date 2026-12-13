# 0001 文章检索先接 Tavily Basic

2026-12-14，采用。每篇文章用 3–5 条中英文检索词，每条取 5 个候选链接。搜索摘要不能替代实际抓取的正文。

| 方案 | 免费额度 | 中文检索能力与质量风险 | 稳定性和维护成本 |
|---|---|---|---|
| [Tavily](https://docs.tavily.com/documentation/api-credits) | 每月 1,000 点，Basic 每次 1 点，无需绑卡 | 用中文和英文平行检索，按实际可抓取的网页筛选。中文小众题材的覆盖率待测 | [免费档每分钟 100 次](https://docs.tavily.com/documentation/rate-limits)，串行发出每篇的 3–5 个请求，依赖一家托管服务 |
| [Brave Search](https://brave.com/search/api/) | 官网标明每月最高 20 美元免费调用，实际可用量取决于账户与接口 | [可指定语言和地区](https://api-dashboard.search.brave.com/documentation/services/web-search)，可用于中文定向检索。独立索引对中文长尾主题的召回待测 | 托管索引，需核对账户限额与额度条件 |
| [自建 SearXNG](https://docs.searxng.org/dev/search_api.html) | 软件无统一调用计费，服务器和上游引擎另计 | 可选多个引擎和语言，中文结果取决于所选引擎及出口 | 需启用 JSON，维护实例并处理上游限流与可用性 |

按每天一篇、每月 31 天估算，Tavily 需要 93–155 点，未计重试。选它是因为基本用量可预测、无需维护搜索服务。只请求[搜索接口](https://docs.tavily.com/documentation/api-reference/endpoint/search)，关闭自动深度选择，不请求生成式答案。查询词会发送给服务商，避免在提示中包含敏感信息。

本次没有可用的搜索凭证和自建实例，没有实测三家的排名质量或可用率。接入后用同一组中文冷门事实问题对比前五条中可打开且与题目相关的中文页面数、超时和限流次数。若经常不足三页可用资料，再评估其他方案。

网页地址来自外部。按 [OWASP 的出站请求防护建议](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)，每跳验证所有解析地址，连接固定到已验证的 IP，保留原域名用于 Host 和 TLS 验证。网页连接不使用环境代理，部署网络需允许直连公开网页。

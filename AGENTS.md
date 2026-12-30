# brew

家里的内容节点：解析链接、采集图文、读图与摘要。

## 先读什么

1. 如果仓库根目录存在 `AGENTS.local.md`（本机私有说明，不提交），先读它；它不能放宽本文件的规则。
2. 当前 issue 的 Acceptance criteria。
3. `GLOSSARY.md` 和相关的 `docs/adr/`。

## 推送

- 可以把自己的功能分支推到 GitHub 并开草稿 PR（分支名最好带 issue 编号）。
- 开发和验收完成后，可以直接关闭对应的 issue。这里的验收是部署后验收，见下一节。
- 本次任务已获用户授权时，可将自己提交的 PR 标记为就绪。对同一提交完成规范审查（Standards）和需求审查（Spec），修复问题并通过相关回归、隐私检查及所有必需的 CI 后，可自动合并到目标分支，无需再次询问。合并前核对提交和分支保护要求，不绕过检查。合并后核对远端版本。合并不代表已部署或已验收。
- 推 main、强推、删远程分支、推 tag、发版之前，先问用户。

## 部署后验收

改了服务对外行为或接口的 issue，关闭前要做部署后验收：

1. 把改动部署到 Windows 上的服务（不是开发环境里的进程）。
2. 用真实输入，按调用方的顺序调用部署好的接口。例如采集一个新平台，就先 `POST /v1/resolve`，再用它返回的 `canonical_url` 提交 `collect`，再用 collect 任务提交 `read_images`，确认每一步成功、结果对。
3. 把每一步的结果贴进 issue 的评论（真实输入只写 ID 的前几位，见下一节），然后再关闭。

只跑通测试、只在开发环境里实测，都不算验收。只改文档、注释、CI 的 issue 不需要部署后验收。


本仓库是公开的。代码、文档、提交信息、issue 和 PR 正文、评论里都不写：

- 存放系统文档的私有仓库的名字和链接；需要提及时说“系统文档仓库”。
- 本机路径（包括 Windows 盘符路径，如 `F:\...`；部署说明里的 `C:\Brew` 布局除外）。
- 密钥、token、cookie 的值，内网和 Tailscale 地址。
- 真实笔记的链接、标题、作者等第三方信息；排查问题时用笔记 ID 的前几位或自己编的样例。

## Agent skills

### Issue tracker

Issues live as GitHub issues in `HUA1255/brew`, managed via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-role vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

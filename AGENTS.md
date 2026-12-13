# brew

家里的内容节点：解析链接、采集图文、读图与摘要。

## 先读什么

1. 如果仓库根目录存在 `AGENTS.local.md`（本机私有说明，不提交），先读它；它不能放宽本文件的规则。
2. 当前 issue 的 Acceptance criteria。
3. `GLOSSARY.md` 和相关的 `docs/adr/`。

## 推送

- 可以把自己的功能分支推到 GitHub 并开草稿 PR（分支名最好带 issue 编号）。
- 开发和验收完成后，可以直接关闭对应的 issue。
- 推 main、强推、删远程分支、推 tag、发版、合并 PR 之前，先问用户。

## 公开仓库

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

# 用 AI Agent 部署 Brew

[← 返回 README](../README.md) · [English](agent-deploy.en.md)

把 [README 里的提示词](../README.md#让-ai-agent-帮你部署)发给 Claude Code、Codex 等编程 Agent。以下步骤写给 Agent 看。每一步都有“检查”项，满足后再进入下一步。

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

纯采集按[快速上手](../README.md#快速上手)解析并采集，经结果中每个 `download_url` 带上 Bearer token 下载原图并核对内容。仅在配置文本模型并允许调用时才测试摘要。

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

检查：任务状态变为 `succeeded`，结果里有 `type` 和 `markdown`。完成后用 `DELETE /v1/jobs/{id}` 删掉测试任务。小红书链接的验收请用户提供一条自己的笔记链接，按[快速上手](../README.md#快速上手)里的命令执行。

**6. 升级**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -Tag '<新版本>'
```

跟随 `main` 升级时省略 `-Tag '<新版本>'`。脚本会停服务、更新代码、重新同步依赖、保留现有 token、key 和模型配置，再重启服务并做健康检查。回滚到已发布版本就用对应的 tag 再跑一遍。

## 出问题时

- 先看 `C:\Brew\logs\brew-server.log`，服务起不来时看同目录的 `BrewService.err.log` 和 `BrewService.wrapper.log`。
- 读图失败时，日志里有模型网关返回的原因（截断到 500 字，不含图片和 key）。
- 公众号长链接要求验证时，换回分享时的原短链。X 帖子能解析但配图下不来时，检查服务能否访问 `pbs.twimg.com`，必要时单独配置 `BREW_X_MEDIA_PROXY` 并重启服务。
- 不要手动修改 `C:\Brew\app` 里的代码，升级时会被覆盖。

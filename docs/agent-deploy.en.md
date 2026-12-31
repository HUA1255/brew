# Deploy Brew with an AI agent

[← Back to README](../README.en.md) · [中文](agent-deploy.md)

Paste the prompt from the [README](../README.en.md#let-an-ai-agent-deploy-it) into Claude Code, Codex or another coding agent. The steps below are written for the agent. Each has a "Check"; move on only when it passes.

**1. Check the environment (read-only)**

```powershell
[System.Environment]::OSVersion.Version
uv --version
git --version
Get-NetTCPConnection -LocalPort 17498 -State Listen -ErrorAction SilentlyContinue   # should be empty
```

Check: every command prints normally and port 17498 is free. If uv or Git is missing, tell the user and let them decide whether to install it.

**2. Get the code and check out the latest release**

For collection without a model key, WeChat, X, HEIC conversion or essay jobs, stay on `main`. Skip the last two lines below.

```powershell
git clone https://github.com/HUA1255/brew.git
Set-Location brew
$tag = git describe --tags '--abbrev=0'
git checkout $tag
```

Check: `git status` is clean and the checkout is on `main` or the chosen tag.

**3. Dry-run the install (changes nothing)**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -DryRun
```

Check: exit code 0, the output lists every install step and the settings keys it will write, and `C:\Brew` was not created.

**4. Install (needs administrator rights; ask the user first)**

Skip keys for collection only on `main`. For older releases or model support, ask the user to set `BREW_OPENCODE_API_KEY` in the current session or in `C:\Brew\secrets\settings.env`, and `BREW_SEARCH_API_KEY` if they want essay jobs. Omit `-Tag $tag` if you stayed on `main` in step 2.

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag $tag
```

Check:

```powershell
Get-Service Brew                                     # Status is Running
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

`/v1/health` returns 200. Verify the deployed `commit`, `ready=true` and any expected model status. For essay jobs, check that `search.configured` is `true`. This checks the configuration without validating the key. Keep the token in the session’s environment and never print it.

**5. End-to-end check**

For collection only, follow [Getting started](../README.en.md#getting-started) and verify each original file via its `download_url` with Bearer authentication. Run this summary check only with an authorized text model.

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

Check: the job reaches `succeeded` and the result has `type` and `markdown`. Delete the test job with `DELETE /v1/jobs/{id}` afterwards. To check Xiaohongshu links, ask the user for a link to one of their own notes and use the commands in [Getting started](../README.en.md#getting-started).

**6. Upgrade**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -Tag '<new version>'
```

To track `main`, omit `-Tag '<new version>'`. The script stops the service, updates the code, syncs dependencies, keeps the existing token, key and model settings, restarts the service and runs the health check. To roll back, run it again with the desired release tag.

## When something goes wrong

- Read `C:\Brew\logs\brew-server.log` first. If the service will not start, read `BrewService.err.log` and `BrewService.wrapper.log` in the same folder.
- When image reading fails, the log has the reason returned by the model gateway (truncated to 500 characters, without images or keys).
- If a long WeChat URL triggers verification, retry with the original short link. If an X post resolves but its images fail to download, check access to `pbs.twimg.com` from the service. Set `BREW_X_MEDIA_PROXY` if necessary and restart the service.
- Do not edit the code in `C:\Brew\app` by hand; upgrades overwrite it.

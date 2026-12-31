<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" width="100%" alt="Brew: a self-hosted content node that turns links and raw material into finished writing">
</picture>

# Brew

[简体中文](README.md) · [Getting started](#getting-started) · [Architecture](#architecture) · [API reference (Chinese)](docs/api.md) · [Operations (Chinese)](deploy/README.md)

Brew is a self-hosted content node. Give it a Xiaohongshu (RedNote), WeChat or X link and it brings back the text and original images, reads the text in the images, and writes a summary. Give it a topic and it searches the web and writes a short essay in Chinese with citations.

It runs as a Windows service, needs no GPU, and offers an HTTP API that returns structured JSON.

> **Disclaimer**: Brew is for personal study and for organizing content you saved yourself. Follow each platform's terms and robots rules. Do not use it for bulk scraping, republishing or commercial purposes. Page requests are at least 6 seconds apart by default. X links go to the third-party FxTwitter service by default, and regular posts may fall back to X's official embed API. You are responsible for how you use it.

## What it does

| Job | You send | You get | Keys needed | Version |
| --- | --- | --- | --- | --- |
| **Collect** | A Xiaohongshu note | Text, author, tags, engagement counts, watermark-free originals, live-photo clips | None on `main` | v1.0.0 and later |
| **Collect** | A WeChat article or X post | Markdown text and images in order | None | `main` |
| **Read images** | Collected images | Text in each image and a description | Model | v1.0.0 and later, HEIC conversion on `main` |
| **Summarize** | Transcripts, body text and image text, alone or combined | Markdown organized by type, such as meeting, lecture or video | Model | v1.0.0 and later |
| **Essay** | A topic, or nothing | A short Chinese essay with numbered citations and references | Model, search | `main` |

- For videos, Brew returns a download URL. It does not download or transcribe them. Pass the URL to [BeeBox](https://github.com/HUA1255/beebox), then send the transcript back for a summary.
- If one image fails, the others still come back.
- Jobs are stored in SQLite and continue after a restart.

**Tested on real content**: all 30 sampled Xiaohongshu notes (15 image posts, 15 videos) resolved. All 9 originals of one post downloaded in a single run. BeeBox transcribed a resolved video URL, and 3 sampled URLs still worked 1 hour 19 minutes later.

## Getting started

**You need**

- Windows 10/11 or Windows Server, Git for Windows, and [uv](https://docs.astral.sh/uv/)
- For image reading, summaries and essays: an [opencode go](https://opencode.ai) API key
- For essays: a Tavily search key as well. See [enabling web search](deploy/README.md#启用联网写作) (Chinese)

**1. Install**

Clone the repository and run this from its root in an administrator PowerShell:

```powershell
# Omit this assignment for collection only on main
$env:BREW_OPENCODE_API_KEY = "<your opencode go key>"
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag v1.0.0
```

This installs `v1.0.0`. For WeChat, X, essays and collection without a key, run it from `main` and remove `-Tag v1.0.0`.

**2. Load the token and check the service**

The installer generates a random token. Every endpoint needs it.

```powershell
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

**3. Collect a note**

```powershell
$url = 'https://www.xiaohongshu.com/explore/<note id>?xsec_token=...'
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

See the [API reference](docs/api.md) for other jobs, and [operations](deploy/README.md) for upgrades, uninstalling, credentials and logs (both in Chinese).

## Let an AI agent deploy it

Open Claude Code, Codex or another coding agent on the target Windows machine and send it this. It will follow the [deployment steps](docs/agent-deploy.en.md) and check each one.

```text
Please deploy Brew (https://github.com/HUA1255/brew) on this Windows machine.
First read docs/agent-deploy.en.md and deploy/README.md in full, then follow the steps.
Rules:
1. Before any step that needs administrator rights or registers or changes a system service, explain what it will do and wait for my confirmation.
2. Confirm every step with the check described in the guide. If one fails, read the logs to find the cause; do not skip or work around checks.
3. Never print, log or commit the token, model key, search key or any cookie.
4. I will set the model and search keys myself in the environment or settings.env. Do not ask me for them in plain text.
5. When done, tell me the installed version, the service status, the /v1/health result and the result of the test job.
```

## Architecture

[![Brew architecture: the API accepts links and material, a job queue runs collecting, image reading, summarizing and essay writing, and results stay on the machine](docs/assets/architecture.en.png)](docs/assets/architecture.en.svg)

Every job uses the same endpoints for submitting, polling and fetching results, in the same style as BeeBox. See the [design notes](docs/design.en.md) for the reasoning and the job flow.

Brew works on its own. It is also part of DSH, a personal content workflow:

[![The DSH system: Beer hands recordings and links to Home, Home dispatches them to BeeBox and Brew, and results return to Beer](docs/assets/system.en.png)](docs/assets/system.en.svg)

[Beer](https://github.com/HUA1255/beer-platform), the writing workspace, submits material. [Home](https://github.com/HUA1255/dsh-home), the job gateway, dispatches it. [BeeBox](https://github.com/HUA1255/beebox) transcribes. Brew collects, reads images, summarizes and writes.

## Known limitations

- Single links only. No profiles, collections, search pages or comments.
- Collection can break when Xiaohongshu, WeChat or X changes its pages. If Xiaohongshu asks for a login, you have to upload a cookie.
- Essays only use public pages reachable by direct connection, and fail with fewer than 3 usable pages. Citation numbers are checked. Check the claims yourself.
- One job runs at a time, with no priorities.
- Models are limited to the OpenAI-compatible API of the opencode go gateway.
- All callers share the same data. Do not expose Brew to the internet.
- The service install is Windows-only. macOS and Linux can run Brew in the foreground.

See the [design notes](docs/design.en.md#known-limitations) for the full list.

## Development

Run in the foreground:

```powershell
uv sync
$env:BREW_API_TOKEN = "a random string"
$env:BREW_DATA_DIR = "C:\Brew\data"
# Omit this assignment for collection only on main
$env:BREW_OPENCODE_API_KEY = "<your opencode go key>"
uv run python -m brew.server --host 127.0.0.1 --port 17498
```

Tests run fully offline, with no network or keys:

```powershell
uv run pytest -q
```

[Configuration and API](docs/configuration.en.md) · [Design notes](docs/design.en.md) · [Development rules](AGENTS.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

## License

Brew's Xiaohongshu parsing core is ported from [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader) (Copyright (C) JoeanAmier and contributors, GPL-3.0, upstream commit `e4fc8a61630bbe59c5002e1461302ff90eb1172b`). Because it contains GPL-3.0 derivative code, Brew as a whole is released under [GPL-3.0](LICENSE).

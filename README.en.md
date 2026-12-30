<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
  <img src="docs/assets/banner-light.png" alt="Brew: links and raw material in, usable content out. Xiaohongshu links, images and transcripts go through resolving, collecting, image reading and summarizing to become structured JSON" width="100%">
</picture>

**A self-hosted content node.**

Xiaohongshu (RedNote) links, WeChat articles, X posts, images, transcripts and text go in. Metadata, original images, image text and summaries organized by type come out. Give Brew a topic and it can also search the web and draft a short essay in Chinese with citations.<br>
Job results come back as structured JSON. All scraping and model calls start from your own machine, and no GPU is needed.

<p><a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square" alt="license"></a> <img src="https://img.shields.io/badge/stack-FastAPI_·_SQLite-0b84fe?style=flat-square" alt="stack"> <img src="https://img.shields.io/badge/version-1.0.0-blue?style=flat-square" alt="version"> <img src="https://img.shields.io/badge/platform-Windows_·_no_GPU-555?style=flat-square" alt="platform"></p>

<p><a href="README.md">简体中文</a> · <a href="#getting-started">Getting started</a> · <a href="#ai-agent-deployment-guide">AI agent deployment</a> · <a href="docs/api.md">API reference (Chinese)</a> · <a href="deploy/README.md">Deployment and operations (Chinese)</a></p>

</div>

---

> **Disclaimer**: Brew is meant for personal study and for organizing content you have saved yourself. When fetching content from Xiaohongshu, WeChat or X, follow each platform's terms of service and robots rules and keep the request rate low (by default at least 6 seconds between requests to the same platform for a page or post). Do not use it for bulk scraping, republishing or commercial purposes. Brew sends X links to FxTwitter by default and can fall back to X’s official embed service for regular posts. You are responsible for how you use it.

## Why Brew

| | |
| --- | --- |
| 📚 **Essays with citations** | Submit `{"kind":"essay"}` to let Brew pick a topic, or use `prompt` to guide it and `avoid_titles` to skip past titles. Only pages Brew fetched and the essay cited appear in the references, in order of first use. See the [API reference](docs/api.md#联网写作essay) |
| 🔗 **Paste a link, get the note** | Short `xhslink` links shared from the app and long `xiaohongshu.com` or `rednote.com` links resolve synchronously to note type, title, author, tags, engagement counts and video URL. WeChat articles come back as Markdown with images in order. X supports regular posts and long-form articles, with direct MP4 links for videos and GIFs |
| 🖼️ **Original images** | Downloads watermark-free Xiaohongshu originals and live-photo clips, and saves WeChat and X images in order. Use the same token to download files from the server. The default retention period is 30 days |
| 👀 **Image reading** | A cloud vision model reads the text on each image and describes it. HEIC, AVIF and oversized images are converted to JPEG first, and one failed image does not fail the rest |
| 📝 **Summaries by type** | Meetings, spoken ideas, lectures, videos and image posts each have their own prompt. Without a type, the model classifies first; if it cannot, the material is summarized as a meeting with a note saying so |
| 🧺 **Several materials, one summary** | Transcripts, body text and image text can be submitted together, so a mixed image-and-video note gets a single summary |
| 🔌 **One job API** | A single `/v1/jobs` resource with a `kind` per capability. Submitting, polling, fetching results, cancelling and retrying work the same way as in [BeeBox](https://github.com/HUA1255/beebox) |
| 💪 **Survives restarts** | Jobs live in SQLite. After a restart, queued and running jobs run again automatically |
| 🔒 **Write-only secrets** | Every endpoint needs a Bearer token by default. Model keys and Xiaohongshu cookies never appear in responses, logs or errors |
| 🛠️ **Low-maintenance operations** | Runs as a Windows service that starts at boot and restarts 5 seconds after a crash. One script handles both first install and upgrades, with `-DryRun` to preview the plan |

## Real-world results

From real runs on a home Windows host:

- **30 real notes** (15 image posts, 15 videos) all resolved. `xhslink` short links and `rednote.com` links both work; profile and collection links are rejected as designed.
- **A 9-image post**: resolved and collected in one go, all 9 files downloaded.
- **HEIC images**: the model gateway rejects HEIC; after conversion to JPEG the image was re-read successfully, yielding 366 characters of text.
- **Video URLs**: a resolved `video_url` was handed to BeeBox's direct-media job and transcribed successfully. Rechecked 1 hour 19 minutes later, all 3 sampled URLs were still valid.
- **Tests**: All tests run fully offline, with no network, model key or real Xiaohongshu pages.

## What it is good for

- **Organizing saved notes**: turn saved Xiaohongshu posts, WeChat articles and X posts into material with images, image text and a summary, ready for your own notes.
- **Writing with sources**: give Brew a topic, let it search, read and draft, then follow the numbered references to check the original pages.
- **Turning video notes into text**: Brew resolves the video URL, a transcription service such as BeeBox transcribes it, and the transcript comes back to Brew for a summary.
- **Summarizing recordings**: send transcripts of meetings, lectures or spoken notes and get structured Markdown organized by type.
- **Giving AI agents eyes for content**: an agent calls `/v1` to get structured notes, image text and summaries, then searches, writes or answers questions with them.

Brew is the content node of DSH, a personal content workflow: the front end handles recording, material and writing; the gateway, home, orchestrates jobs, sending transcription to the speech node [BeeBox](https://github.com/HUA1255/beebox) and scraping, image reading and summarizing to Brew. Brew exposes a generic `/v1` API and does not depend on the rest of DSH, so it works on its own.

---

## Contents

1. [Getting started](#getting-started)
2. [AI agent deployment guide](#ai-agent-deployment-guide)
3. [Design choices](#design-choices)
4. [Architecture](#architecture)
5. [Known limitations](#known-limitations)
6. [Roadmap](#roadmap)
7. [Configuration, API and development](#configuration-api-and-development)

---

## Getting started

**Requirements**: Windows 10/11 or Windows Server, [uv](https://docs.astral.sh/uv/), and Git for Windows. On `main`, collection works without a model key. Image reading, summaries and essays require an [opencode go](https://opencode.ai) key. uv provides Python 3.12 from the lock file. No GPU needed. Only essay jobs require a Tavily key (`BREW_SEARCH_API_KEY`). See [enabling web search for essays](deploy/README.md#启用联网写作) (Chinese).

**Choosing a version**: The command below pins `v1.0.0`. Collection without a model key, WeChat, X, HEIC conversion and essay jobs were added after that release. To use them, run the installer from `main` and omit `-Tag v1.0.0`.

**Production install** (registers a Windows service that starts at boot and restarts on crash). From the repository root, in an administrator PowerShell:

```powershell
# Omit this assignment for collection only on main
$env:BREW_OPENCODE_API_KEY = "<your opencode go key>"
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -GitRemote https://github.com/HUA1255/brew.git -Tag v1.0.0
```

The installer generates a random token in `C:\Brew\secrets\settings.env`. Every endpoint needs it:

```powershell
$env:BREW_API_TOKEN = ((Get-Content C:\Brew\secrets\settings.env | Select-String '^BREW_API_TOKEN=').Line -split '=', 2)[1]
$h = @{ Authorization = "Bearer $env:BREW_API_TOKEN" }
Invoke-RestMethod -Headers $h http://127.0.0.1:17498/v1/health
```

**Resolve and collect a note**:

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

On `main`, you can also set `$url` to a WeChat article or a single X post. If the job collected images, submit `{kind: "read_images", source_job_id: <collect job id>}` to read the images, then send the `material` from its result as a `kind: "ocr"` material in a summary job. Request and result formats for each job are in the [API reference](docs/api.md) (Chinese).

**Development or a temporary run**:

```powershell
uv sync
$env:BREW_API_TOKEN = "a random string"
$env:BREW_DATA_DIR = "C:\Brew\data"
# Omit this assignment for collection only on main
$env:BREW_OPENCODE_API_KEY = "<your opencode go key>"
uv run python -m brew.server --host 127.0.0.1 --port 17498
```

All installer options, upgrades, uninstalling, secret files and logs are in [deploy/README.md](deploy/README.md) (Chinese).

---

## AI agent deployment guide

Installing, upgrading and verifying Brew are fully scripted, and each step has a checkable result, so the job suits coding agents such as Claude Code or Codex.

### Prompt for the agent

Open an agent on the target Windows machine and send it this:

```text
Please deploy Brew (https://github.com/HUA1255/brew) on this Windows machine.
First read the "AI agent deployment guide" in README.en.md and deploy/README.md in full, then follow the steps.
Rules:
1. Before any step that needs administrator rights or registers or changes a system service, explain what it will do and wait for my confirmation.
2. Confirm every step with the check described in the guide. If one fails, read the logs to find the cause; do not skip or work around checks.
3. Never print, log or commit the token, model key, search key or any cookie.
4. I will set the model and search keys myself in the environment or settings.env. Do not ask me for them in plain text.
5. When done, tell me the installed version, the service status, the /v1/health result and the result of the test job.
```

### Steps for the agent

The steps below are written for the agent. Each has a "Check"; move on only when it passes.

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

For collection only, follow [Getting started](#getting-started) and verify each original file via its `download_url` with Bearer authentication. Run this summary check only with an authorized text model.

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

Check: the job reaches `succeeded` and the result has `type` and `markdown`. Delete the test job with `DELETE /v1/jobs/{id}` afterwards. To check Xiaohongshu links, ask the user for a link to one of their own notes and use the commands in [Getting started](#getting-started).

**6. Upgrade**

```powershell
powershell -ExecutionPolicy Bypass -File .\deploy\install.ps1 -Tag '<new version>'
```

To track `main`, omit `-Tag '<new version>'`. The script stops the service, updates the code, syncs dependencies, keeps the existing token, key and model settings, restarts the service and runs the health check. To roll back, run it again with the desired release tag.

### When something goes wrong

- Read `C:\Brew\logs\brew-server.log` first. If the service will not start, read `BrewService.err.log` and `BrewService.wrapper.log` in the same folder.
- When image reading fails, the log has the reason returned by the model gateway (truncated to 500 characters, without images or keys).
- If a long WeChat URL triggers verification, retry with the original short link. If an X post resolves but its images fail to download, check access to `pbs.twimg.com` from the service. Set `BREW_X_MEDIA_PROXY` if necessary and restart the service.
- Do not edit the code in `C:\Brew\app` by hand; upgrades overwrite it.

---

## Design choices

### Product shape: an API-only content node

Brew was split out of the gateway, home. home used to orchestrate and also carry scraping, prompts and model calls, so its responsibilities kept growing. Under the rule "the gateway only orchestrates, nodes do the processing", every capability that scrapes the web or calls a large model lives in Brew.

**Why API only**
- Scraping and summarizing are capabilities others call: the gateway, a script or an AI agent. There is no need for yet another workbench.
- Brew returns job results as structured JSON, with separate downloads for files such as images. Callers decide how to display the results, so you can switch front ends without changing Brew.
- It uses the same job API shape as BeeBox, so the gateway needs one set of calling, polling and retry code.

### Xiaohongshu scraping: ported from XHS-Downloader

| Part | Choice | Why |
| --- | --- | --- |
| Parsing core | Ported from [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader) (GPL-3.0) | Its link rules, page-state parsing and ways of getting original images and video URLs are proven by many users. It was rewritten as small modules for Brew's HTTP service; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the mapping |
| Requests | `curl_cffi` with a Chrome fingerprint | Plain HTTP clients are easily blocked |
| Cookies | None by default; one automatic guest cookie when blocked; manual upload as a last resort | No QR-code login and no stored account. Cookies live in their own file, so updating one needs no restart |
| Rate | By default, page requests are at least 6 seconds apart. On connection errors, Brew retries once in a fresh session | Polite to the platform and less likely to get blocked |
| Not done | Comments, signed APIs, bulk scraping | Comments need signed APIs, which are hard and risky, and beyond personal organizing |

### Models: a cloud gateway, no local GPU

Summaries, essays and image reading use the OpenAI-compatible API of [opencode go](https://opencode.ai). The defaults are `deepseek-v4.1-flash` for summaries and essays and `qwen-vl-max` for images. You can change both. The only GPU at home is reserved for speech transcription. Cloud text and vision models are better and need no VRAM management.

### Deployment: a native Windows service

| Choice | Why |
| --- | --- |
| Native Windows, dependencies locked by **uv** | Runs on the same host as BeeBox with the same toolchain; `uv sync --frozen` keeps production and development identical |
| **WinSW** service wrapper | Starts at boot without a login and restarts 5 seconds after a crash; the WinSW download is checked against its SHA256 |
| Deploy by **git tag** or track `main` | Pin a release by tag or omit `-Tag` to follow the default branch. `/v1/health` reports the deployed commit |
| Port, folder and service name kept apart from BeeBox | Port `17498`, root `C:\Brew`, service `Brew`; the installer checks for conflicts |

### Tech stack

| Layer | Choice | Why |
| --- | --- | --- |
| Web framework | FastAPI + Uvicorn | Generates OpenAPI natively, so the API contract becomes a snapshot test |
| Storage | SQLite + a local data folder | No separate database process for a single-machine service |
| Job execution | In-process single-thread worker | Volumes are small; one job at a time is simplest and naturally limits request rates to the platform and models |
| Scraping | curl_cffi + httpx + lxml | Chrome fingerprint for Xiaohongshu, httpx for WeChat, X and essay sources, lxml for HTML parsing |
| Model calls | httpx | OpenAI-compatible API; tests use `MockTransport` as a fake model |
| Images | Pillow + pillow-heif | Converts formats the model rejects into JPEG |
| Dependencies | uv + `uv.lock` | Reproducible and fast |

### Security and data

- **Every endpoint needs a Bearer token by default**, including `/v1/health`. Tokens in URL parameters are rejected so they never end up in logs.
- `/docs`, `/redoc` and `/openapi.json` are off by default; the committed `openapi.json` snapshot is the contract.
- The service stores the model key, search key and token in `secrets\settings.env`, and the Xiaohongshu cookie in `secrets\xiaohongshu-cookies.txt`. Only SYSTEM and Administrators can read the `secrets` folder.
- For essays, Tavily receives the search terms. The text model receives the prompt, past titles and excerpts from fetched pages. Keep sensitive information out of these inputs.
- The cookie upload endpoint is **write-only**; `/v1/health` reports at most where the cookie came from (`absent` / `guest` / `uploaded`).
- Collected files are kept for 30 days by default and cleaned up automatically; callers can delete jobs and files at any time.

---

## Architecture

### Layers

The diagram follows a Xiaohongshu note. WeChat articles and X posts use the same resolve, collect and image-reading steps. Essays search and fetch their own sources and share the text model used for summaries.

<p align="center">
  <img src="docs/assets/architecture.en.png" alt="Brew architecture: callers reach the /v1 API layer over HTTP with a Bearer token; the synchronous resolve endpoint calls the Xiaohongshu scraper directly; jobs go into a SQLite job table and an in-process worker dispatches them by kind to collect, read images and summarize; collecting downloads original images to local files through the scraper, while image reading and summarizing call the opencode go gateway through the model client; the right side lists storage, reliability and security" width="100%">
</p>

### How a note flows through Brew

```text
POST /v1/resolve (sync)          recognize link → fetch page → parse type, metadata, video URL
POST /v1/jobs {kind: collect}    → queued
  └─ worker                      fetch page → parse → download originals and live-photo videos, up to 4 at a time → record files
  └─ succeeded                   result: text, tags, author, counts, files[]; files cleaned up after 30 days
POST /v1/jobs {kind: read_images, source_job_id}
  └─ worker                      per image: convert unsupported formats to JPEG → vision model reads text and content
  └─ succeeded                   result: text and description per image, plus the joined material
POST /v1/jobs {kind: summary, materials: [transcript / text / image text]}
  └─ worker                      (if no type given) classify → summarize with the prompt for that type
  └─ succeeded                   result: {type, markdown}
```

For Xiaohongshu and X video posts, Brew resolves `video_url` without downloading the video. The caller sends it to a transcription service and returns the transcript to Brew as a `transcript` material for the summary. Embedded audio and video in WeChat articles appear as placeholders in the text.

You can submit an `essay` job directly. Brew picks a topic, searches, fetches pages and writes the draft. Citation numbers such as `[1]` in `markdown` point to entries in `references`.

### Key design decisions

**① One job resource for every capability**

There is only `/v1/jobs` (with `kind` set to `summary`, `collect`, `read_images` or `essay`), and only five states: `queued / running / succeeded / failed / cancelled`. Details go in `stage`, `error_code` and `retryable`, and every error has the shape `{detail, error_code, stage}`. This matches BeeBox, so callers need one polling loop.

**② Fetching goes through an injected fetcher**

WeChat, X, search and source pages use injectable httpx transports. The application factory supplies a fetcher for Xiaohongshu, using `curl_cffi` in production and local sample pages in tests. Tests also use local search results and source pages, so the whole suite runs offline.

**③ Partial failures stay partial**

When one image fails to read, only that image gets an error code; the others are returned as usual, and the job fails only if every image fails. The reason returned by the model gateway goes into the log, so you can tell a format problem from a quota problem.

**④ Picks up after a restart**

Jobs and their states are in SQLite. On restart, queued jobs continue in their original order and running jobs start over.

**⑤ The API contract is a snapshot**

The committed `openapi.json` at the repository root is the API snapshot. If the implementation drifts from it, the tests fail.

### Directory layout

```text
brew/
  api/          /v1 routes: health, jobs, files, resolve, cookies
  xhs/          Xiaohongshu link recognition, fetching, state parsing, media URLs, cookies (ported from XHS-Downloader)
  links.py      link resolution and image downloads for WeChat and X
  wechat.py     WeChat article text and images
  xposts.py     X posts, long-form articles and direct video URLs
  worker.py     in-process worker that dispatches jobs by kind
  collect.py    collecting and downloading
  vision.py     image reading: format conversion, prompt, result parsing
  summary.py    type classification and per-type summary prompts
  essay.py      topic selection, writing and citation numbering
  search.py     candidate URLs from Tavily
  sources.py    web page fetching, text extraction and source metadata
  llm.py        OpenAI-compatible model client
  store.py      SQLite job and file tables
  retention.py  expired file cleanup
tests/          offline tests and Xiaohongshu sample pages
deploy/         install script, WinSW template, deployment guide
docs/           API reference, issue and label conventions for agents
openapi.json    API contract snapshot
```

---

## Known limitations

- **Platforms**: single Xiaohongshu (including rednote.com) notes, WeChat Official Account articles and X posts. Profile, collection and search links are rejected.
- **Unofficial pages**: parsing relies on the page state embedded in Xiaohongshu's web pages, so a redesign can break it. On a login wall or verification page Brew tries one guest cookie round; if still blocked it returns `VIDEO_LOGIN_REQUIRED` and a cookie has to be uploaded manually.
- **Video**: apart from live-photo clips, Brew returns direct links when available and leaves downloading and transcription to the caller. The lifetime measurement above covers only the three sampled Xiaohongshu links.
- **Essays**: source pages must be public HTML reachable by direct connection. Brew checks every redirect and returns `ESSAY_NOT_ENOUGH_SOURCES` if fewer than three distinct usable pages remain. It checks citation numbers against fetched pages. Check the claims yourself.
- **Comments**: not fetched.
- **Models**: only the OpenAI-compatible API of the opencode go gateway; the vision model must accept images.
- **Queue**: a single worker runs one job at a time, with no priorities.
- **Users**: Brew supports a full-access token and an optional restricted business token. Users share the same data. Keep Brew off the public internet.
- **Deployment**: the service install is Windows-only; macOS and Linux can run it in the foreground for development.

---

## Roadmap

**Near term**
- **Video URL lifetime**: measure validity at +6 hours and +24 hours, to decide whether callers must fetch videos right away.

**Later**
- More content platforms, each with its own link rules and parser.
- Web page text extraction as another kind of summary material.

---

## Configuration, API and development

### Environment variables

| Variable | Description |
| --- | --- |
| `BREW_API_TOKEN` | Bearer token for every endpoint; generated by the installer |
| `BREW_BUSINESS_TOKEN` | Optional separate token for submissions, reads, retries and downloads. Cannot update cookies, cancel jobs or delete data. Rotate the full-access token after migrating callers. |
| `BREW_DATA_DIR` | Data folder: database and collected files |
| `BREW_OPENCODE_API_KEY` | API key for opencode go, optional for collection |
| `BREW_SEARCH_PROVIDER` | Defaults to `tavily`, the only supported provider. See the [search decision](docs/adr/0001-essay-search.md) (Chinese) |
| `BREW_SEARCH_API_KEY` | Tavily key for `essay` jobs only. Other jobs work without it |
| `BREW_SUMMARY_MODEL` / `BREW_VISION_MODEL` | Summary and essay model / vision model, default `deepseek-v4.1-flash` / `qwen-vl-max` |
| `BREW_RETENTION_DAYS` | Days to keep collected files, default 30 |
| `BREW_X_MIN_INTERVAL` | Minimum seconds between X API requests, default 6 |
| `BREW_X_API_BASE` | FxTwitter API base URL, default `https://api.fxtwitter.com` |
| `BREW_X_MEDIA_PROXY` | Proxy URL for image downloads from `pbs.twimg.com` only. Leave empty for the HTTPX defaults |
| `BREW_X_API_HOST` | Optional Host header for self-hosted instances. See the [API reference](docs/api.md) (Chinese) |
| `BREW_WECHAT_MIN_INTERVAL` | Minimum seconds between WeChat page requests, default 6 |
| `BREW_XHS_MIN_INTERVAL` | Minimum seconds between Xiaohongshu page requests, default 6 |

Environment variables take precedence over settings in `secrets\settings.env` with two exceptions. The Windows service created by the installer reads `BREW_ACCESS_MODE` and `BREW_TRUSTED_IP` only from the settings file. In the foreground, use `BREW_SETTINGS_FILE` to specify a file. See [deploy/README.md](deploy/README.md#环境变量) (Chinese) for more options.

### Main endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /v1/health` | Service status, deployed commit, text model reachability, vision and search configuration, queue length, cookie source |
| `GET /v1/capabilities` | Capability manifest and readiness. On success, check the active business access mode in the `X-Node-Access-Mode` response header (`token`, `local` or `trusted_network`). |
| `POST /v1/resolve` | Resolve a Xiaohongshu, WeChat or X link synchronously |
| `POST /v1/jobs` | Submit a `summary`, `collect`, `read_images` or `essay` job |
| `GET /v1/jobs` · `GET /v1/jobs/{id}` | Job list / job status |
| `GET /v1/jobs/{id}/result` | Result of a succeeded job |
| `POST /v1/jobs/{id}/cancel` · `/retry` | Cancel / retry |
| `GET /v1/jobs/{id}/files` | Collected files with download URLs |
| `PUT /v1/xiaohongshu/cookies` | Upload a cookie manually; write-only |

Request and result formats and error codes are in the [API reference](docs/api.md) (Chinese); the full contract is [`openapi.json`](openapi.json). After changing routes or schemas, regenerate and commit it:

```powershell
uv run python scripts/export_openapi.py
```

### Tests

```powershell
uv run pytest -q
```

All tests run offline with a fake model, local Xiaohongshu sample pages and a fake fetcher; no network or real key needed. The deployment test runs `deploy/install.ps1 -DryRun` for real and is skipped outside Windows.

### Further reading

- [docs/api.md](docs/api.md): API reference (Chinese)
- [deploy/README.md](deploy/README.md): deployment and operations (Chinese)
- [AGENTS.md](AGENTS.md): development rules and workflow
- [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): sources and changes of the ported code

## License

Brew's Xiaohongshu parsing core is ported from [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader) (Copyright (C) JoeanAmier and contributors, GPL-3.0, upstream commit `e4fc8a61630bbe59c5002e1461302ff90eb1172b`). Because it contains GPL-3.0 derivative code, Brew as a whole is released under [GPL-3.0](LICENSE).

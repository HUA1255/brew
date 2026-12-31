# Brew design notes

[← Back to README](../README.en.md) · [中文](design.md)

Why Brew is built this way, how a job moves through it, and what comes next.

## Choices and reasons

### Product shape: an API-only content node

Brew was split out of the gateway, home. home used to orchestrate and also carry scraping, prompts and model calls, so its responsibilities kept growing. Under the rule "the gateway only orchestrates, nodes do the processing", every capability that scrapes the web or calls a large model lives in Brew.

**Why API only**
- Scraping and summarizing are capabilities others call: the gateway, a script or an AI agent. There is no need for yet another workbench.
- Brew returns job results as structured JSON, with separate downloads for files such as images. Callers decide how to display the results, so you can switch front ends without changing Brew.
- It uses the same job API shape as BeeBox, so the gateway needs one set of calling, polling and retry code.

### Xiaohongshu scraping: ported from XHS-Downloader

| Part | Choice | Why |
| --- | --- | --- |
| Parsing core | Ported from [XHS-Downloader](https://github.com/JoeanAmier/XHS-Downloader) (GPL-3.0) | Its link rules, page-state parsing and ways of getting original images and video URLs are proven by many users. It was rewritten as small modules for Brew's HTTP service; see [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) for the mapping |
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

## Architecture

### Layers

The diagram follows a Xiaohongshu note. WeChat articles and X posts use the same resolve, collect and image-reading steps. Essays search and fetch their own sources and share the text model used for summaries.

[![Brew architecture: the API accepts links and material, a job queue runs collecting, image reading, summarizing and essay writing, and results stay on the machine](assets/architecture.en.png)](assets/architecture.en.svg)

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

## Known limitations

- **Platforms**: single Xiaohongshu (including rednote.com) notes, WeChat Official Account articles and X posts. Profile, collection and search links are rejected.
- **Unofficial pages**: parsing relies on the page state embedded in Xiaohongshu's web pages, so a redesign can break it. On a login wall or verification page Brew tries one guest cookie round; if still blocked it returns `VIDEO_LOGIN_REQUIRED` and a cookie has to be uploaded manually.
- **Video**: apart from live-photo clips, Brew returns direct links when available and leaves downloading and transcription to the caller. Only three Xiaohongshu links were sampled for lifetime, and all still worked after 1 hour 19 minutes.
- **Essays**: source pages must be public HTML reachable by direct connection. Brew checks every redirect and returns `ESSAY_NOT_ENOUGH_SOURCES` if fewer than three distinct usable pages remain. It checks citation numbers against fetched pages. Check the claims yourself.
- **Comments**: not fetched.
- **Models**: only the OpenAI-compatible API of the opencode go gateway; the vision model must accept images.
- **Queue**: a single worker runs one job at a time, with no priorities.
- **Users**: Brew supports a full-access token and an optional restricted business token. Users share the same data. Keep Brew off the public internet.
- **Deployment**: the service install is Windows-only; macOS and Linux can run it in the foreground for development.

## Roadmap

**Near term**
- **Video URL lifetime**: measure validity at +6 hours and +24 hours, to decide whether callers must fetch videos right away.

**Later**
- More content platforms, each with its own link rules and parser.
- Web page text extraction as another kind of summary material.

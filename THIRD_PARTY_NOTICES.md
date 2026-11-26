# Third-party notices

Brew contains code ported from **XHS-Downloader**, a GPL-3.0 project. The
ported modules are derivative works and remain under the GNU General Public
License v3.0; the full license text is in the repository root `LICENSE`.

## XHS-Downloader

- Upstream: <https://github.com/JoeanAmier/XHS-Downloader>
- Copyright (C) JoeanAmier and contributors.
- License: GNU General Public License v3.0.
- Upstream commit used for the port: `e4fc8a61630bbe59c5002e1461302ff90eb1172b`
  (2026-11-25). Package metadata still says `2.8`; `source/module/static.py`
  reports `2.9 beta`.
- Upstream Python requirement: `>=3.12`.

### Ported files and source references

The port lives in `brew/xhs/` and was rewritten for Brew's HTTP service shape;
it is not a copy of the upstream package tree.

| Brew file | Upstream source | What was used |
|---|---|---|
| `brew/xhs/urls.py` | `source/application/app.py` (`LINK_XHS`, `SHARE`, `USER`, `SHORT`, `ID`, `extract_links`, `extract_link_id`) | Link recognition rules, note-id extraction, short-link handling. |
| `brew/xhs/parser.py` | `source/expansion/converter.py`, `source/application/explore.py` | `__INITIAL_STATE__` extraction/cleaning, PC/phone state shapes, field mapping. |
| `brew/xhs/media.py` | `source/application/video.py`, `source/application/image.py` | Video selection (`originVideoKey` / stream), image tokens, live-photo URLs. |
| `brew/xhs/client.py` | `source/application/request.py` (`Html.request_url`) | Single page request per link, redirect handling, page-request pacing. |
| `brew/xhs/fetcher.py` | `source/module/manager.py`, `source/module/static.py`, `source/application/request.py` | `curl_cffi` session settings, Chrome impersonation, accept/referer headers, cookie parsing, sync-to-async cookie fix. |

### Modifications made for Brew

- The upstream code is split into small modules with a protocol-based fetcher;
  page fetching is injected through the application factory and never starts
  from an import or test path.
- Non-empty `new Set([...])` / `new Map([...])` literals are removed with a
  string- and bracket-aware scanner instead of the upstream empty-literal
  replacements. `undefined`, `NaN`, `Infinity`, and trailing commas are also
  tolerated; unparsable state is treated as "no usable state".
- `rednote.com/explore` links and note links without `www.` are accepted; the
  full query string (including `xsec_token`) is preserved. Bare profiles,
  boards, collections, and search pages raise `UNSUPPORTED_URL`.
- Image tokens fall back per image (`fileId` → `urlDefault` → `urlPre`) rather
  than choosing one extractor for the whole list.
- Missing `video.media.stream` is guarded; video selection still prefers
  `originVideoKey`, then the highest-resolution stream (`backupUrls[0]`, then
  `masterUrl`).
- Cookie-bearing requests use `AsyncSession`; the upstream synchronous
  `curl_cffi.requests.get` call is removed.
- There are no internal network retries. A login/verification page fails
  immediately after one request with `VIDEO_LOGIN_REQUIRED`.
- Page requests are spaced by a monotonic per-platform limiter
  (`BREW_XHS_MIN_INTERVAL`) and wrapped in Brew error codes.

## Python dependencies

Runtime dependencies and their licenses are recorded by `uv.lock`; this notice
covers the intentionally ported source code above.

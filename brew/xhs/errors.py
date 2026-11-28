"""Map fetcher failures to the shared Brew API error codes and log them.

Log lines carry the diagnostic fields (stage, curl cause, elapsed time) but
only the URL's host and path: ``xsec_token``-style query parameters and cookie
values never reach the Brew log.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from brew.errors import ApiError
from brew.xhs.fetcher import FetchNetworkError, FetchTimeout


def host_path(url: str) -> str:
    """Reduce a URL to host + path, dropping the query and fragment."""
    parts = urlsplit(url)
    return f"{parts.hostname or ''}{parts.path or '/'}"


def format_fetch_failure(
    *,
    stage: str,
    url: str,
    elapsed_ms: float,
    error: BaseException | None = None,
    http_status: int | None = None,
) -> str:
    """Build the one-line WARNING for a failed page or media request."""
    fields = [f"stage={stage}", f"elapsed_ms={int(elapsed_ms)}"]
    if error is not None:
        fields.append(f"exception={type(error).__name__}")
        cause = getattr(error, "cause", None)
        if cause is None:
            fields.extend(("curl_code=-", "curl_message=-"))
        else:
            fields.append(f"curl_code={cause.code}")
            fields.append(f"curl_message={cause.message!r}")
    if http_status is not None:
        fields.append(f"http_status={http_status}")
    fields.append(f"url={host_path(url)}")
    return " ".join(fields)


def map_fetch_error(
    error: Exception,
    *,
    stage: str,
    timeout_detail: str,
    network_detail: str,
) -> ApiError:
    """Translate a fetch exception; unknown exceptions are re-raised."""
    if isinstance(error, FetchTimeout):
        raise ApiError(504, timeout_detail, "DOWNLOAD_TIMEOUT", stage) from error
    if isinstance(error, FetchNetworkError):
        raise ApiError(
            502,
            f"{network_detail}（{error.reason}）",
            "DOWNLOAD_NETWORK_ERROR",
            stage,
        ) from error
    raise error


def http_status_error(
    status_code: int, *, stage: str, detail: str
) -> ApiError:
    """An upstream HTTP error behaves like a retryable network failure."""
    return ApiError(
        502, f"{detail}（HTTP {status_code}）", "DOWNLOAD_NETWORK_ERROR", stage
    )

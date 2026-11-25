"""Map fetcher failures to the shared Brew API error codes."""

from __future__ import annotations

from brew.errors import ApiError
from brew.xhs.fetcher import FetchNetworkError, FetchTimeout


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
            502, network_detail, "DOWNLOAD_NETWORK_ERROR", stage
        ) from error
    raise error


def http_status_error(
    status_code: int, *, stage: str, detail: str
) -> ApiError:
    """An upstream HTTP error behaves like a retryable network failure."""
    return ApiError(
        502, f"{detail}（HTTP {status_code}）", "DOWNLOAD_NETWORK_ERROR", stage
    )

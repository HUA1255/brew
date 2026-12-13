"""Search returns candidate URLs only. Never pass search snippets to the writer."""

import httpx

from brew.config import Settings
from brew.errors import ApiError

ENDPOINT = "https://api.tavily.com/search"


async def search(settings: Settings, queries: list[str], transport=None) -> list[str]:
    urls = {}
    try:
        async with httpx.AsyncClient(
            transport=transport,
            headers={"Authorization": f"Bearer {settings.search_api_key}"},
            timeout=20,
            follow_redirects=False,
        ) as client:
            for query in queries:
                response = await client.post(
                    ENDPOINT,
                    json={
                        "query": query,
                        "search_depth": "basic",
                        "max_results": 5,
                        "auto_parameters": False,
                        "include_answer": False,
                    },
                )
                if response.status_code in (401, 403):
                    raise ApiError(502, "搜索认证失败", "SEARCH_UNAUTHORIZED", "search")
                if response.status_code in (429, 432, 433):
                    raise ApiError(
                        429, "搜索限流或配额不足", "SEARCH_RATE_LIMITED", "search"
                    )
                response.raise_for_status()
                results = response.json()["results"]
                if not isinstance(results, list):
                    raise TypeError
                for item in results[:5]:
                    url = item.get("url") if isinstance(item, dict) else None
                    if (
                        isinstance(url, str)
                        and url
                        and settings.search_api_key not in url
                    ):
                        urls[url.partition("#")[0]] = None
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        # Exceptions, response bodies and headers may contain credentials.
        raise ApiError(502, "搜索服务不可用", "SEARCH_UNREACHABLE", "search") from None
    return list(urls)

"""OpenAI-compatible client for the opencode go gateway."""

from __future__ import annotations

import uuid

import httpx

CHAT_PATH = "/inference/go/openai/v1/chat/completions"
DEFAULT_TIMEOUT = 120.0
DEFAULT_SESSION_PREFIX = "brew-"


class LLMError(Exception):
    """A model call failed; ``error_code`` is one of the MODEL_* codes."""

    def __init__(self, error_code: str, detail: str):
        super().__init__(detail)
        self.error_code = error_code
        self.detail = detail


class LLMClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        transport: httpx.AsyncBaseTransport | httpx.BaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        session_id: str | None = None,
    ):
        self.model = model
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "x-opencode-session": session_id
                or DEFAULT_SESSION_PREFIX + uuid.uuid4().hex[:12],
            },
            transport=transport,
            timeout=httpx.Timeout(timeout),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "LLMClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.aclose()

    async def probe(self, prompt: str = "ping", max_tokens: int = 32) -> bool:
        """Return True when the gateway answers 2xx.

        The body is intentionally ignored: reasoning models can spend a tiny
        token budget entirely on ``reasoning_content`` and return an empty
        ``content`` even though the endpoint is healthy. ``complete()`` stays
        strict for real jobs, where empty content is a bad response.
        """
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "max_tokens": max_tokens,
        }
        try:
            response = await self._http.post(CHAT_PATH, json=payload)
        except httpx.TransportError:
            return False
        return 200 <= response.status_code < 300

    async def complete(
        self,
        messages: list[dict],
        temperature: float = 0.2,
        max_tokens: int | None = None,
        purpose: str = "摘要",
    ) -> str:
        payload: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        try:
            response = await self._http.post(CHAT_PATH, json=payload)
        except httpx.TransportError as exc:
            raise LLMError(
                "MODEL_UNREACHABLE",
                f"连不上 opencode go 的模型接口（或超时）：{exc}",
            ) from exc

        if response.status_code in (401, 403):
            raise LLMError(
                "MODEL_UNAUTHORIZED",
                "opencode go 不认这个 API key，请检查 BREW_OPENCODE_API_KEY",
            )
        if response.status_code >= 400:
            raise LLMError(
                "MODEL_UPSTREAM_ERROR",
                f"opencode go 模型接口返回 {response.status_code}，{purpose}失败",
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError(
                "MODEL_BAD_RESPONSE",
                f"opencode go 返回的内容不是 JSON，{purpose}失败",
            ) from exc

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                "MODEL_BAD_RESPONSE",
                f"opencode go 的模型响应格式看不懂（接口可能改了），{purpose}失败",
            ) from exc

        if not isinstance(content, str) or not content.strip():
            raise LLMError(
                "MODEL_BAD_RESPONSE",
                f"opencode go 的模型响应格式看不懂（接口可能改了），{purpose}失败",
            )
        return content

    async def complete_vision(
        self,
        text: str,
        image_data_url: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str:
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": text},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        )
        return await self.complete(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            purpose="读图",
        )

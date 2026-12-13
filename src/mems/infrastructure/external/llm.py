"""LLM provider adapters."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

from openai import AsyncOpenAI
from pydantic import SecretStr

from mems.config import settings

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    """Async chat provider with an explicit resource lifecycle."""

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.7,
        json_mode: bool = False,
    ) -> str:
        """Send a non-streaming chat request."""

    async def close(self) -> None:
        """Release provider resources, if any."""

    async def aclose(self) -> None:
        await self.close()


class DisabledLLMProvider(LLMProvider):
    """Allow service composition without enabling LLM requests."""

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.7,
        json_mode: bool = False,
    ) -> str:
        raise ValueError("LLM_PROVIDER is disabled")


class OpenAILLMProvider(LLMProvider):
    """OpenAI-compatible chat provider owning a reusable async SDK client."""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        base_url: str = "https://api.openai.com/v1",
        timeout: float = 300.0,
    ):
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.timeout = timeout
        self._client: AsyncOpenAI | None = None
        self._client_lock = asyncio.Lock()

    async def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            async with self._client_lock:
                if self._client is None:
                    self._client = AsyncOpenAI(
                        api_key=self.api_key,
                        base_url=self.base_url,
                        timeout=self.timeout,
                        max_retries=0,  # extraction owns the bounded two-attempt policy
                    )
        return self._client

    async def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.7,
        json_mode: bool = False,
    ) -> str:
        client = await self._get_client()
        model = model or self.model
        request_kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if json_mode:
            request_kwargs["response_format"] = {"type": "json_object"}
        try:
            response = await client.chat.completions.create(**request_kwargs)
        except Exception as exc:
            logger.error(
                "LLM request failed",
                exc_info=True,
                extra={
                    "event": "llm.request.failed",
                    "model": model,
                    "error_type": type(exc).__name__,
                    "result": "failed",
                },
            )
            raise
        return response.choices[0].message.content or ""

    async def close(self) -> None:
        async with self._client_lock:
            client = self._client
            self._client = None
        if client is not None:
            await client.close()


def _secret_text(value: SecretStr | str) -> str:
    """Read a configured secret while tolerating string test doubles."""
    return value.get_secret_value() if isinstance(value, SecretStr) else value


def get_llm_provider() -> LLMProvider:
    """Build the configured LLM provider without opening a connection."""
    if settings.LLM_PROVIDER is None:
        return DisabledLLMProvider()
    if settings.LLM_PROVIDER == "openai":
        api_key = _secret_text(settings.OPENAI_LLM_API_KEY)
        if not api_key:
            raise ValueError("OPENAI_LLM_API_KEY is not configured")
        return OpenAILLMProvider(
            api_key=api_key,
            model=settings.OPENAI_LLM_MODEL,
            base_url=settings.OPENAI_LLM_BASE_URL,
            timeout=float(settings.OPENAI_LLM_TIMEOUT),
        )
    raise ValueError(f"Unknown LLM_PROVIDER: {settings.LLM_PROVIDER}")


_llm_provider: LLMProvider | None = None
_disabled_llm_provider = DisabledLLMProvider()


async def get_llm_service() -> LLMProvider:
    """Return the cached provider, honoring the enable switch before the cache."""
    global _llm_provider
    if settings.LLM_PROVIDER is None:
        return _disabled_llm_provider
    if settings.LLM_PROVIDER != "openai":
        raise ValueError(f"Unknown LLM_PROVIDER: {settings.LLM_PROVIDER}")
    if _llm_provider is None:
        _llm_provider = get_llm_provider()
    return _llm_provider


async def close_llm_service() -> None:
    """Close and reset the cached provider without creating it."""
    global _llm_provider
    provider = _llm_provider
    _llm_provider = None
    if provider is not None:
        await provider.close()

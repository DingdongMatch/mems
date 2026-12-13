from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr

from mems.config import settings
from mems.infrastructure.external import llm
from mems.interfaces.api import dependencies


def _sdk_client(content: str | None = "response"):
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(return_value=response))),
        close=AsyncMock(),
    )


@pytest.fixture(autouse=True)
async def isolate_llm_service(monkeypatch):
    monkeypatch.setattr(llm, "_llm_provider", None)
    monkeypatch.setattr(settings, "LLM_PROVIDER", "openai")
    monkeypatch.setattr(settings, "OPENAI_LLM_API_KEY", SecretStr("test-key"))
    yield
    await llm.close_llm_service()


@pytest.fixture
def sdk(monkeypatch):
    client = _sdk_client()
    factory = Mock(return_value=client)
    monkeypatch.setattr(llm, "AsyncOpenAI", factory)
    return SimpleNamespace(client=client, factory=factory)


@pytest.mark.parametrize("api_key", [SecretStr("llm-key"), "llm-key"])
async def test_factory_uses_independent_configuration_and_delays_sdk_creation(
    monkeypatch, sdk, api_key
):
    monkeypatch.setattr(settings, "OPENAI_LLM_API_KEY", api_key)
    monkeypatch.setattr(settings, "OPENAI_LLM_BASE_URL", "https://llm.example/v1")
    monkeypatch.setattr(settings, "OPENAI_LLM_MODEL", "llm-model")
    monkeypatch.setattr(settings, "OPENAI_LLM_TIMEOUT", 42)
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_API_KEY", SecretStr("embed-key"))
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_BASE_URL", "https://embed.example/v1")
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_MODEL", "embed-model")
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_TIMEOUT", 12.5)

    provider = llm.get_llm_provider()
    assert isinstance(provider, llm.OpenAILLMProvider)
    sdk.factory.assert_not_called()
    assert (provider.api_key, provider.base_url, provider.model, provider.timeout) == (
        "llm-key", "https://llm.example/v1", "llm-model", 42.0,
    )
    messages = [{"role": "user", "content": "memory input"}]
    assert await provider.chat(messages) == "response"
    sdk.factory.assert_called_once_with(
        api_key="llm-key", base_url="https://llm.example/v1", timeout=42.0, max_retries=0
    )
    sdk.client.chat.completions.create.assert_awaited_once_with(
        model="llm-model", messages=messages, temperature=0.7
    )
    await provider.close()


def test_factory_rejects_missing_llm_key_without_embedding_fallback(monkeypatch, sdk):
    monkeypatch.setattr(settings, "OPENAI_LLM_API_KEY", SecretStr(""))
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_API_KEY", SecretStr("embed-key"))
    with pytest.raises(ValueError, match="OPENAI_LLM_API_KEY is not configured"):
        llm.get_llm_provider()
    sdk.factory.assert_not_called()


async def test_unknown_provider_is_rejected_even_with_a_cached_service(monkeypatch, sdk):
    await llm.get_llm_service()
    monkeypatch.setattr(settings, "LLM_PROVIDER", "unknown")
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER: unknown"):
        llm.get_llm_provider()
    with pytest.raises(ValueError, match="Unknown LLM_PROVIDER: unknown"):
        await llm.get_llm_service()
    sdk.factory.assert_not_called()


async def test_provider_preserves_model_override_json_mode_and_request_options(sdk):
    provider = await llm.get_llm_service()
    sdk.client.chat.completions.create.return_value.choices[0].message.content = '{"ok": true}'
    messages = [{"role": "user", "content": "memory input"}]
    response = await provider.chat(
        messages, model="custom-model", temperature=0.1, json_mode=True
    )
    assert response == '{"ok": true}'
    sdk.client.chat.completions.create.assert_awaited_once_with(
        model="custom-model",
        messages=messages,
        temperature=0.1,
        response_format={"type": "json_object"},
    )


@pytest.mark.parametrize("content", [None, ""])
async def test_provider_returns_empty_string_for_empty_content(sdk, content):
    provider = await llm.get_llm_service()
    sdk.client.chat.completions.create.return_value.choices[0].message.content = content
    assert await provider.chat([]) == ""


async def test_provider_logs_request_failure_and_propagates_original_exception(sdk, caplog):
    provider = await llm.get_llm_service()
    error = RuntimeError("upstream unavailable")
    sdk.client.chat.completions.create.side_effect = error
    with caplog.at_level(logging.ERROR, logger=llm.__name__):
        with pytest.raises(RuntimeError) as raised:
            await provider.chat([], model="custom-model")
    assert raised.value is error
    sdk.client.chat.completions.create.assert_awaited_once()
    record = next(record for record in caplog.records if record.name == llm.__name__)
    assert record.event == "llm.request.failed"
    assert record.model == "custom-model"
    assert record.error_type == "RuntimeError"
    assert record.result == "failed"
    assert record.exc_info[1] is error


async def test_concurrent_requests_reuse_one_lazily_created_client(sdk):
    providers = await asyncio.gather(*(llm.get_llm_service() for _ in range(8)))
    provider = providers[0]
    assert all(item is provider for item in providers)
    async with provider._client_lock:
        tasks = [asyncio.create_task(provider.chat([])) for _ in providers]
        await asyncio.sleep(0)
        sdk.factory.assert_not_called()
    assert await asyncio.gather(*tasks) == ["response"] * 8
    sdk.factory.assert_called_once()
    assert sdk.client.chat.completions.create.await_count == 8


async def test_provider_instances_keep_separate_clients_and_configuration(monkeypatch, sdk):
    second_client = _sdk_client("second response")
    sdk.factory.side_effect = [sdk.client, second_client]
    first = llm.OpenAILLMProvider("first-key", "first-model", "https://first.example/v1", 11)
    second = llm.OpenAILLMProvider("second-key", "second-model", "https://second.example/v1", 22)
    monkeypatch.setattr(settings, "OPENAI_LLM_MODEL", "unrelated-model")
    assert await first.chat([]) == "response"
    assert await second.chat([]) == "second response"
    assert [call.kwargs for call in sdk.factory.call_args_list] == [
        {"api_key": "first-key", "base_url": "https://first.example/v1", "timeout": 11, "max_retries": 0},
        {"api_key": "second-key", "base_url": "https://second.example/v1", "timeout": 22, "max_retries": 0},
    ]
    sdk.client.chat.completions.create.assert_awaited_once_with(
        model="first-model", messages=[], temperature=0.7
    )
    second_client.chat.completions.create.assert_awaited_once_with(
        model="second-model", messages=[], temperature=0.7
    )
    await first.close()
    second_client.close.assert_not_awaited()
    await second.close()


async def test_provider_close_is_idempotent_and_client_can_be_recreated(sdk):
    provider = llm.OpenAILLMProvider("test-key")
    await provider.close()
    sdk.factory.assert_not_called()
    await provider.chat([])
    await provider.close()
    await provider.aclose()
    sdk.client.close.assert_awaited_once()
    replacement = _sdk_client()
    sdk.factory.return_value = replacement
    await provider.chat([])
    assert sdk.factory.call_count == 2
    await provider.close()
    replacement.close.assert_awaited_once()


async def test_service_close_resets_cache_without_creating_a_client(sdk):
    await llm.close_llm_service()
    provider = await llm.get_llm_service()
    await llm.close_llm_service()
    await llm.close_llm_service()
    sdk.factory.assert_not_called()
    assert await llm.get_llm_service() is not provider


async def test_service_close_closes_cached_provider_once_and_allows_recreation(sdk):
    provider = await llm.get_llm_service()
    await provider.chat([])
    await llm.close_llm_service()
    await llm.close_llm_service()
    sdk.client.close.assert_awaited_once()
    replacement = await llm.get_llm_service()
    assert replacement is not provider
    sdk.factory.assert_called_once()
    sdk.factory.return_value = _sdk_client()
    await replacement.chat([])
    assert sdk.factory.call_count == 2


async def test_disabled_service_needs_no_credentials_and_does_not_initialize_sdk(monkeypatch, sdk):
    monkeypatch.setattr(settings, "LLM_PROVIDER", None)
    monkeypatch.setattr(settings, "OPENAI_LLM_API_KEY", SecretStr(""))
    monkeypatch.setattr(settings, "OPENAI_EMBEDDING_API_KEY", SecretStr(""))
    assert isinstance(llm.get_llm_provider(), llm.DisabledLLMProvider)
    provider = await llm.get_llm_service()
    assert isinstance(provider, llm.DisabledLLMProvider)
    assert await dependencies.get_llm_port() is provider
    with pytest.raises(ValueError, match="LLM_PROVIDER is disabled"):
        await provider.chat([])
    await provider.close()
    await llm.close_llm_service()
    sdk.factory.assert_not_called()


async def test_disabled_gate_bypasses_cached_openai_provider_and_still_closes_it(monkeypatch, sdk):
    enabled = await llm.get_llm_service()
    await enabled.chat([])
    monkeypatch.setattr(settings, "LLM_PROVIDER", None)
    disabled = await llm.get_llm_service()
    assert isinstance(disabled, llm.DisabledLLMProvider)
    with pytest.raises(ValueError, match="LLM_PROVIDER is disabled"):
        await disabled.chat([])
    assert sdk.client.chat.completions.create.await_count == 1
    await llm.close_llm_service()
    sdk.client.close.assert_awaited_once()
    monkeypatch.setattr(settings, "LLM_PROVIDER", "openai")
    assert isinstance(await llm.get_llm_service(), llm.OpenAILLMProvider)
    assert await llm.get_llm_service() is not enabled

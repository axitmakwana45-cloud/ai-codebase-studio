from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.ai.llm_gateway import (
    AIModelNotConfiguredError,
    LLMGateway,
)
from app.services.ai.providers.base import (
    LLMAuthenticationError,
    LLMMessage,
    LLMResponse,
    LLMTimeoutError,
)


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setattr(
        "app.services.ai.llm_gateway.get_settings",
        lambda: SimpleNamespace(
            AI_REQUEST_TIMEOUT=1,
            AI_MAX_RETRIES=1,
        ),
    )
    model_config = MagicMock()
    model_config.get_configuration.return_value = SimpleNamespace(
        provider="openai",
        model_name="saved-model",
    )
    credentials = MagicMock()
    credentials.get_api_key.return_value = "user-key"
    result = LLMResponse(
        content="answer",
        provider="openai",
        model="saved-model",
    )
    adapter = MagicMock()
    adapter.generate = AsyncMock(return_value=result)

    service = LLMGateway(
        credential_service=credentials,
        model_config_service=model_config,
    )
    service.providers = {"openai": adapter}
    service.max_retries = 1
    return SimpleNamespace(
        service=service,
        model_config=model_config,
        credentials=credentials,
        adapter=adapter,
        result=result,
    )


@pytest.mark.asyncio
async def test_gateway_enforces_saved_model_and_user_key(gateway):
    messages = [LLMMessage(role="user", content="question")]

    result = await gateway.service.generate(
        MagicMock(),
        user_id=12,
        messages=messages,
    )

    assert result is gateway.result
    request = gateway.adapter.generate.await_args.kwargs["request"]
    assert request.model == "saved-model"
    assert request.messages == tuple(messages)
    assert gateway.adapter.generate.await_args.kwargs["api_key"] == "user-key"
    gateway.credentials.get_api_key.assert_called_once_with(
        gateway.model_config.get_configuration.call_args.args[0],
        user_id=12,
        provider="openai",
    )


@pytest.mark.asyncio
async def test_gateway_retries_transient_timeout(gateway, monkeypatch):
    gateway.adapter.generate.side_effect = [
        LLMTimeoutError("temporary"),
        gateway.result,
    ]
    sleep = AsyncMock()
    monkeypatch.setattr(
        "app.services.ai.llm_gateway.asyncio.sleep",
        sleep,
    )

    result = await gateway.service.generate(
        MagicMock(),
        user_id=12,
        messages=[LLMMessage(role="user", content="question")],
    )

    assert result is gateway.result
    assert gateway.adapter.generate.await_count == 2
    sleep.assert_awaited_once_with(0.5)


@pytest.mark.asyncio
async def test_gateway_does_not_retry_authentication_failure(gateway):
    gateway.adapter.generate.side_effect = LLMAuthenticationError("invalid key")

    with pytest.raises(LLMAuthenticationError):
        await gateway.service.generate(
            MagicMock(),
            user_id=12,
            messages=[LLMMessage(role="user", content="question")],
        )

    gateway.adapter.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_gateway_requires_selected_model(gateway):
    gateway.model_config.get_configuration.return_value = None

    with pytest.raises(AIModelNotConfiguredError):
        await gateway.service.generate(
            MagicMock(),
            user_id=12,
            messages=[LLMMessage(role="user", content="question")],
        )

    gateway.credentials.get_api_key.assert_not_called()

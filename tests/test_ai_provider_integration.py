
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.ai.llm_gateway import (
    LLMGateway,
    LLMGatewayError,
    AIModelNotConfiguredError,
    UnsupportedAIProviderError,
)

from app.services.ai.model_config_service import (
    SUPPORTED_PROVIDERS,
)

from app.services.ai.providers.base import (
    LLMMessage,
    LLMResponse,
    LLMAuthenticationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMProviderUnavailableError,
)

USER_ID = 1

API_KEY = "mock-provider-api-key"

PROVIDERS = [
    ("openai", "test-openai-model"),
    ("anthropic", "test-anthropic-model"),
    ("groq", "test-groq-model"),
    ("google", "test-google-model"),
]

MESSAGES = [
    LLMMessage(
        role="system",
        content="You are a repository assistant.",
    ),
    LLMMessage(
        role="user",
        content="Explain this repository.",
    ),
]

# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies(monkeypatch):

    db = MagicMock()

    credential_service = MagicMock()

    credential_service.get_api_key.return_value = (
        API_KEY
    )

    model_config_service = MagicMock()

    configuration = SimpleNamespace(
        provider="openai",
        model_name="test-openai-model",
    )

    model_config_service.get_configuration.return_value = (
        configuration
    )

    gateway = LLMGateway(
        credential_service=credential_service,
        model_config_service=model_config_service,
    )

    gateway.max_retries = 2

    adapters = {}

    for provider, model in PROVIDERS:

        adapter = MagicMock()

        adapter.generate = AsyncMock(
            return_value=LLMResponse(
                content="Repository explanation",
                provider=provider,
                model=model,
            )
        )

        adapters[provider] = adapter

    gateway.providers = adapters

    sleep = AsyncMock()

    monkeypatch.setattr(
        "app.services.ai.llm_gateway.asyncio.sleep",
        sleep,
    )

    return SimpleNamespace(
        db=db,
        gateway=gateway,
        configuration=configuration,
        credential_service=credential_service,
        model_config_service=model_config_service,
        adapters=adapters,
        sleep=sleep,
    )

async def generate(
    dependencies,
    user_id=USER_ID,
    messages=None,
):

    return await dependencies.gateway.generate(
        dependencies.db,
        user_id=user_id,
        messages=(
            MESSAGES
            if messages is None
            else messages
        ),
    )

def assert_no_provider_called(dependencies):

    for adapter in dependencies.adapters.values():

        adapter.generate.assert_not_awaited()

# ==========================================
# Provider registry consistency
# ==========================================

def test_supported_provider_registry_consistent():

    assert set(SUPPORTED_PROVIDERS) == (
        LLMGateway.SUPPORTED_PROVIDERS
    )

def test_all_supported_adapters_registered():

    gateway = LLMGateway(
        credential_service=MagicMock(),
        model_config_service=MagicMock(),
    )

    assert set(gateway.providers) == (
        gateway.SUPPORTED_PROVIDERS
    )

# ==========================================
# Provider routing
# ==========================================

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,model",
    PROVIDERS,
)
async def test_selected_provider_and_model(
    dependencies,
    provider,
    model,
):

    dependencies.configuration.provider = (
        provider
    )

    dependencies.configuration.model_name = (
        model
    )

    result = await generate(dependencies)

    assert result.provider == provider
    assert result.model == model

    dependencies.model_config_service \
        .get_configuration.assert_called_once_with(
            dependencies.db,
            user_id=USER_ID,
        )

    dependencies.credential_service \
        .get_api_key.assert_called_once_with(
            dependencies.db,
            user_id=USER_ID,
            provider=provider,
        )

    adapter = dependencies.adapters[provider]

    adapter.generate.assert_awaited_once()

    arguments = adapter.generate.call_args.kwargs

    request = arguments["request"]

    assert request.model == model
    assert request.messages == tuple(MESSAGES)
    assert arguments["api_key"] == API_KEY

    for name, other_adapter in (
        dependencies.adapters.items()
    ):

        if name != provider:

            other_adapter.generate \
                .assert_not_awaited()

@pytest.mark.asyncio
async def test_provider_switch_uses_latest_configuration(
    dependencies,
):

    first = await generate(dependencies)

    assert first.provider == "openai"

    dependencies.configuration.provider = (
        "google"
    )

    dependencies.configuration.model_name = (
        "test-google-model"
    )

    second = await generate(dependencies)

    assert second.provider == "google"

    assert second.model == (
        "test-google-model"
    )

    dependencies.adapters["openai"] \
        .generate.assert_awaited_once()

    dependencies.adapters["google"] \
        .generate.assert_awaited_once()

    assert (
        dependencies.model_config_service
        .get_configuration.call_count == 2
    )

# ==========================================
# User credential isolation
# ==========================================

@pytest.mark.asyncio
async def test_each_user_uses_own_configuration_and_key(
    dependencies,
):

    configurations = {
        1: SimpleNamespace(
            provider="openai",
            model_name="user-one-model",
        ),
        2: SimpleNamespace(
            provider="openai",
            model_name="user-two-model",
        ),
    }

    credentials = {
        1: "mock-key-user-one",
        2: "mock-key-user-two",
    }

    dependencies.model_config_service \
        .get_configuration.side_effect = (
            lambda db, *, user_id:
            configurations[user_id]
        )

    dependencies.credential_service \
        .get_api_key.side_effect = (
            lambda db, *, user_id, provider:
            credentials[user_id]
        )

    await generate(
        dependencies,
        user_id=1,
    )

    await generate(
        dependencies,
        user_id=2,
    )

    calls = (
        dependencies.adapters["openai"]
        .generate.await_args_list
    )

    assert len(calls) == 2

    assert (
        calls[0].kwargs["request"].model
        == "user-one-model"
    )

    assert (
        calls[0].kwargs["api_key"]
        == "mock-key-user-one"
    )

    assert (
        calls[1].kwargs["request"].model
        == "user-two-model"
    )

    assert (
        calls[1].kwargs["api_key"]
        == "mock-key-user-two"
    )

# ==========================================
# Configuration validation
# ==========================================

@pytest.mark.asyncio
async def test_missing_model_configuration(
    dependencies,
):

    dependencies.model_config_service \
        .get_configuration.return_value = None

    with pytest.raises(
        AIModelNotConfiguredError
    ):

        await generate(dependencies)

    dependencies.credential_service \
        .get_api_key.assert_not_called()

    assert_no_provider_called(dependencies)

@pytest.mark.asyncio
async def test_unsupported_provider(
    dependencies,
):

    dependencies.configuration.provider = (
        "unsupported-provider"
    )

    with pytest.raises(
        UnsupportedAIProviderError
    ):

        await generate(dependencies)

    dependencies.credential_service \
        .get_api_key.assert_not_called()

    assert_no_provider_called(dependencies)

@pytest.mark.asyncio
async def test_missing_provider_adapter(
    dependencies,
):

    dependencies.gateway.providers = {}

    with pytest.raises(
        UnsupportedAIProviderError
    ):

        await generate(dependencies)

    dependencies.credential_service \
        .get_api_key.assert_not_called()

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "api_key",
    [None, "", "   "],
)
async def test_unavailable_api_key(
    dependencies,
    api_key,
):

    dependencies.credential_service \
        .get_api_key.return_value = api_key

    with pytest.raises(LLMGatewayError):

        await generate(dependencies)

    assert_no_provider_called(dependencies)

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id",
    [0, -1],
)
async def test_invalid_user_id(
    dependencies,
    user_id,
):

    with pytest.raises(ValueError):

        await generate(
            dependencies,
            user_id=user_id,
        )

    dependencies.model_config_service \
        .get_configuration.assert_not_called()

    assert_no_provider_called(dependencies)

@pytest.mark.asyncio
async def test_empty_messages_rejected(
    dependencies,
):

    with pytest.raises(ValueError):

        await generate(
            dependencies,
            messages=[],
        )

    assert_no_provider_called(dependencies)

# ==========================================
# Model enforcement
# ==========================================

@pytest.mark.asyncio
async def test_caller_cannot_override_selected_model(
    dependencies,
):

    with pytest.raises(TypeError):

        await dependencies.gateway.generate(
            dependencies.db,
            user_id=USER_ID,
            messages=MESSAGES,
            model="unauthorized-model",
        )

    assert_no_provider_called(dependencies)

@pytest.mark.asyncio
async def test_generation_parameters_forwarded(
    dependencies,
):

    await dependencies.gateway.generate(
        dependencies.db,
        user_id=USER_ID,
        messages=MESSAGES,
        temperature=0.1,
        max_tokens=1024,
    )

    request = (
        dependencies.adapters["openai"]
        .generate.call_args.kwargs["request"]
    )

    assert request.temperature == 0.1
    assert request.max_tokens == 1024

    assert request.model == (
        dependencies.configuration.model_name
    )

# ==========================================
# Retry and failure handling
# ==========================================

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_class",
    [
        LLMTimeoutError,
        LLMProviderUnavailableError,
    ],
)
async def test_transient_failure_retried(
    dependencies,
    error_class,
):

    adapter = dependencies.adapters["openai"]

    successful_response = (
        adapter.generate.return_value
    )

    adapter.generate.side_effect = [
        error_class("Temporary failure"),
        successful_response,
    ]

    result = await generate(dependencies)

    assert result.content == (
        "Repository explanation"
    )

    assert adapter.generate.await_count == 2

    dependencies.sleep.assert_awaited_once_with(
        0.5
    )

@pytest.mark.asyncio
async def test_retry_limit_enforced(
    dependencies,
):

    adapter = dependencies.adapters["openai"]

    adapter.generate.side_effect = (
        LLMTimeoutError("Provider timeout")
    )

    with pytest.raises(LLMTimeoutError):

        await generate(dependencies)

    assert adapter.generate.await_count == 3

    delays = [
        call.args[0]
        for call in dependencies.sleep.await_args_list
    ]

    assert delays == [0.5, 1.0]

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_class",
    [
        LLMAuthenticationError,
        LLMRateLimitError,
    ],
)
async def test_non_transient_errors_not_retried(
    dependencies,
    error_class,
):

    adapter = dependencies.adapters["openai"]

    adapter.generate.side_effect = (
        error_class("Provider request rejected")
    )

    with pytest.raises(error_class):

        await generate(dependencies)

    adapter.generate.assert_awaited_once()

    dependencies.sleep.assert_not_awaited()

@pytest.mark.asyncio
async def test_no_fallback_to_other_provider(
    dependencies,
):

    dependencies.adapters["openai"] \
        .generate.side_effect = (
            LLMAuthenticationError(
                "Invalid API key"
            )
        )

    with pytest.raises(LLMAuthenticationError):

        await generate(dependencies)

    for provider in [
        "anthropic",
        "groq",
        "google",
    ]:

        dependencies.adapters[provider] \
            .generate.assert_not_awaited()

# ==========================================
# Gateway side effects
# ==========================================

@pytest.mark.asyncio
async def test_gateway_does_not_commit_database(
    dependencies,
):

    await generate(dependencies)

    dependencies.db.commit.assert_not_called()

    dependencies.db.rollback.assert_not_called()

@pytest.mark.asyncio
async def test_gateway_does_not_cache_api_key(
    dependencies,
):

    await generate(dependencies)

    dependencies.credential_service \
        .get_api_key.return_value = (
            "replacement-api-key"
        )

    await generate(dependencies)

    calls = (
        dependencies.adapters["openai"]
        .generate.await_args_list
    )

    assert calls[0].kwargs["api_key"] == API_KEY

    assert calls[1].kwargs["api_key"] == (
        "replacement-api-key"
    )

    assert (
        dependencies.credential_service
        .get_api_key.call_count == 2
    )
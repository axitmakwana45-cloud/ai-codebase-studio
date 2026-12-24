
import asyncio
from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.services.ai.credential_service import CredentialService
from app.services.ai.model_config_service import (
    AIModelConfigurationService,
)
from app.services.ai.providers.base import (
    BaseLLMProvider,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMProviderError,
    LLMTimeoutError,
    LLMProviderUnavailableError,
)
from app.services.ai.providers.openai_provider import OpenAIProvider
from app.services.ai.providers.anthropic_provider import AnthropicProvider
from app.services.ai.providers.groq_provider import GroqProvider
from app.services.ai.providers.google_provider import GoogleProvider

class LLMGatewayError(Exception):
    """Base exception for LLM Gateway operations."""


class AIModelNotConfiguredError(LLMGatewayError):
    """User has not configured an active AI model."""


class UnsupportedAIProviderError(LLMGatewayError):
    """Selected provider is not supported."""


class LLMGateway:
    """
    Central gateway for all AI operations.

    Responsibilities:
    - Retrieve the authenticated user's active model configuration.
    - Retrieve the user's decrypted API key.
    - Select the configured provider.
    - Enforce the user's selected model.
    - Execute requests with centralized retry handling.

    The gateway never stores API keys permanently.
    """

    SUPPORTED_PROVIDERS = {
        "openai",
        "anthropic",
        "groq",
        "google",
    }

    def __init__(
        self,
        credential_service: CredentialService | None = None,
        model_config_service: AIModelConfigurationService | None = None,
    ):
        self.settings = get_settings()

        self.credential_service = (
            credential_service or CredentialService()
        )

        self.model_config_service = (
            model_config_service or AIModelConfigurationService()
        )

        timeout = self.settings.AI_REQUEST_TIMEOUT

        self.providers: dict[str, BaseLLMProvider] = {
            "openai": OpenAIProvider(timeout=timeout),
            "anthropic": AnthropicProvider(timeout=timeout),
            "groq": GroqProvider(timeout=timeout),
            "google": GoogleProvider(timeout=timeout),
        }

        self.max_retries = self.settings.AI_MAX_RETRIES

    async def generate(
        self,
        db: Session,
        *,
        user_id: int,
        messages: Sequence[LLMMessage],
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """
        Generate a response using the user's selected provider and model.

        The model is always loaded from the user's saved configuration.
        Callers cannot override the selected model.
        """

        if user_id <= 0:
            raise ValueError("Invalid user ID.")

        if not messages:
            raise ValueError("At least one message is required.")

        # 1. Retrieve the user's active model configuration.
        configuration = self.model_config_service.get_configuration(
            db,
            user_id=user_id,
        )

        if configuration is None:
            raise AIModelNotConfiguredError(
                "No active AI model is configured for this user."
            )

        provider_name = configuration.provider.strip().lower()

        # 2. Validate the selected provider.
        if provider_name not in self.SUPPORTED_PROVIDERS:
            raise UnsupportedAIProviderError(
                f"Unsupported AI provider: {provider_name}"
            )

        provider = self.providers.get(provider_name)

        if provider is None:
            raise UnsupportedAIProviderError(
                f"No adapter registered for: {provider_name}"
            )

        # 3. Retrieve and decrypt this user's selected provider key.
        api_key = self.credential_service.get_api_key(
            db,
            user_id=user_id,
            provider=provider_name,
        )

        if not api_key or not api_key.strip():
            raise LLMGatewayError(
                "The configured provider API key is unavailable."
            )

        # 4. Always use the saved model configuration.
        request = LLMRequest(
            model=configuration.model_name,
            messages=tuple(messages),
            temperature=temperature,
            max_tokens=max_tokens,
        )

        # 5. Execute with retries for transient failures only.
        for attempt in range(self.max_retries + 1):
            try:
                return await provider.generate(
                    request=request,
                    api_key=api_key,
                )

            except (
                LLMTimeoutError,
                LLMProviderUnavailableError,
            ):
                if attempt >= self.max_retries:
                    raise

                # Exponential backoff: 0.5s, 1s, 2s...
                await asyncio.sleep(0.5 * (2 ** attempt))

            except LLMProviderError:
                # Authentication, rate limits and invalid requests
                # are not retried automatically.
                raise

        raise LLMGatewayError(
            "LLM request failed unexpectedly."
        )


def get_llm_gateway() -> LLMGateway:
    """
    Create an LLM Gateway instance.

    The gateway itself does not hold user-specific credentials.
    """
    return LLMGateway()

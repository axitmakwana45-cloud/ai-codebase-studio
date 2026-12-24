
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal

MessageRole = Literal["system", "user", "assistant", "tool"]

@dataclass(frozen=True)
class LLMMessage:
    role: MessageRole
    content: str

    def __post_init__(self):
        if not self.content.strip():
            raise ValueError("Message content cannot be empty.")

@dataclass(frozen=True)
class LLMRequest:
    model: str
    messages: tuple[LLMMessage, ...]
    temperature: float = 0.2
    max_tokens: int = 2048

    def __post_init__(self):
        if not self.model.strip():
            raise ValueError("Model name cannot be empty.")

        if not self.messages:
            raise ValueError("At least one message is required.")

        if not 0 <= self.temperature <= 2:
            raise ValueError("Temperature must be between 0 and 2.")

        if self.max_tokens < 1:
            raise ValueError("max_tokens must be greater than zero.")

@dataclass(frozen=True)
class LLMResponse:
    content: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None

class LLMProviderError(Exception):
    """Base exception for all LLM provider errors."""

class LLMAuthenticationError(LLMProviderError):
    """Invalid or unauthorized provider API key."""

class LLMRateLimitError(LLMProviderError):
    """Provider rate limit exceeded."""

class LLMTimeoutError(LLMProviderError):
    """Provider request timed out."""

class LLMProviderUnavailableError(LLMProviderError):
    """Provider service is temporarily unavailable."""

class BaseLLMProvider(ABC):
    """
    Common interface for all LLM providers.

    API keys are passed per request and are never stored
    inside provider instances.
    """

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return provider identifier."""

    @abstractmethod
    async def generate(
        self,
        request: LLMRequest,
        api_key: str,
    ) -> LLMResponse:
        """
        Generate an LLM response.

        Args:
            request: Common LLM request.
            api_key: User's decrypted API key.

        Returns:
            Normalized LLMResponse.
        """
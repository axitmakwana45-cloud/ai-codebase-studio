
import httpx

from app.services.ai.providers.base import (
    BaseLLMProvider,
    LLMRequest,
    LLMResponse,
    LLMProviderError,
    LLMAuthenticationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMProviderUnavailableError,
)

class AnthropicProvider(BaseLLMProvider):
    """
    Anthropic Messages API adapter.

    API keys are passed per request and never stored
    in this provider instance.
    """

    BASE_URL = "https://api.anthropic.com/v1/messages"
    API_VERSION = "2023-06-01"

    def __init__(self, timeout: float = 60.0):
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero.")

        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "anthropic"

    async def generate(
        self,
        request: LLMRequest,
        api_key: str,
    ) -> LLMResponse:

        if not api_key or not api_key.strip():
            raise LLMAuthenticationError(
                "Anthropic API key is missing."
            )

        system_messages = [
            message.content
            for message in request.messages
            if message.role == "system"
        ]

        conversation_messages = [
            message
            for message in request.messages
            if message.role != "system"
        ]

        if not conversation_messages:
            raise LLMProviderError(
                "At least one user or assistant message is required."
            )

        if any(
            message.role == "tool"
            for message in conversation_messages
        ):
            raise LLMProviderError(
                "Tool messages are not supported yet."
            )

        payload = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "messages": [
                {
                    "role": message.role,
                    "content": message.content,
                }
                for message in conversation_messages
            ],
            "temperature": request.temperature,
        }

        if system_messages:
            payload["system"] = "\n\n".join(system_messages)

        headers = {
            "x-api-key": api_key.strip(),
            "anthropic-version": self.API_VERSION,
            "content-type": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:
                response = await client.post(
                    self.BASE_URL,
                    headers=headers,
                    json=payload,
                )

        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                "Anthropic request timed out."
            ) from exc

        except httpx.RequestError as exc:
            raise LLMProviderUnavailableError(
                "Could not connect to Anthropic."
            ) from exc

        if response.status_code in (401, 403):
            raise LLMAuthenticationError(
                "Anthropic rejected the API key or access."
            )

        if response.status_code == 429:
            raise LLMRateLimitError(
                "Anthropic rate limit exceeded."
            )

        if response.status_code in (408, 504):
            raise LLMTimeoutError(
                "Anthropic request timed out."
            )

        if response.status_code >= 500:
            raise LLMProviderUnavailableError(
                "Anthropic service is temporarily unavailable."
            )

        if response.status_code >= 400:
            try:
                error_data = response.json()
                error_message = (
                    error_data.get("error", {}).get("message")
                    or "Anthropic rejected the request."
                )
            except (ValueError, AttributeError):
                error_message = "Anthropic rejected the request."

            raise LLMProviderError(error_message)

        try:
            data = response.json()

            content_blocks = data["content"]

            content = "".join(
                block["text"]
                for block in content_blocks
                if block.get("type") == "text"
            )

            if not content:
                raise LLMProviderError(
                    "Anthropic returned no text content."
                )

            usage = data.get("usage") or {}

            return LLMResponse(
                content=content,
                provider=self.provider_name,
                model=data.get("model", request.model),
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                finish_reason=data.get("stop_reason"),
            )

        except LLMProviderError:
            raise

        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "Anthropic returned an invalid response."
            ) from exc
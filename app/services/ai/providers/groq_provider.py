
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

class GroqProvider(BaseLLMProvider):
    """
    Groq Chat Completions API adapter.

    API keys are passed per request and never stored
    in this provider instance.
    """

    BASE_URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, timeout: float = 60.0):
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero.")

        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "groq"

    async def generate(
        self,
        request: LLMRequest,
        api_key: str,
    ) -> LLMResponse:

        if not api_key or not api_key.strip():
            raise LLMAuthenticationError(
                "Groq API key is missing."
            )

        for message in request.messages:
            if message.role == "tool":
                raise LLMProviderError(
                    "Tool messages are not supported yet. "
                    "Tool-call support will be added later."
                )

        payload = {
            "model": request.model,
            "messages": [
                {
                    "role": message.role,
                    "content": message.content,
                }
                for message in request.messages
            ],
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }

        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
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
                "Groq request timed out."
            ) from exc

        except httpx.RequestError as exc:
            raise LLMProviderUnavailableError(
                "Could not connect to Groq."
            ) from exc

        if response.status_code in (401, 403):
            raise LLMAuthenticationError(
                "Groq rejected the API key or access."
            )

        if response.status_code == 429:
            raise LLMRateLimitError(
                "Groq rate limit exceeded."
            )

        if response.status_code in (408, 504):
            raise LLMTimeoutError(
                "Groq request timed out."
            )

        if response.status_code >= 500:
            raise LLMProviderUnavailableError(
                "Groq service is temporarily unavailable."
            )

        if response.status_code >= 400:
            try:
                error_data = response.json()
                error_message = (
                    error_data.get("error", {}).get("message")
                    or "Groq rejected the request."
                )
            except (ValueError, AttributeError):
                error_message = "Groq rejected the request."

            raise LLMProviderError(error_message)

        try:
            data = response.json()

            choice = data["choices"][0]
            message = choice["message"]

            content = message.get("content")

            if not isinstance(content, str):
                raise LLMProviderError(
                    "Groq returned an empty or unsupported response."
                )

            usage = data.get("usage") or {}

            return LLMResponse(
                content=content,
                provider=self.provider_name,
                model=data.get("model", request.model),
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                finish_reason=choice.get("finish_reason"),
            )

        except LLMProviderError:
            raise

        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "Groq returned an invalid response."
            ) from exc
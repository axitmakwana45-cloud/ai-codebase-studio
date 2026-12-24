import httpx
from app.services.ai.providers.base import (
    BaseLLMProvider,
    LLMRequest,
    LLMResponse,
    LLMProviderError,
    LLMAuthenticationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMProviderUnavailableError
)


class OpenAIProvider(BaseLLMProvider):

    """
    OpenAI chat Completions API adapter.
    The API key is received per request.
    It is never stored in this provider instance.
    """


    BASE_URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self,timeout: float = 60.0):

        if timeout <= 0:
            raise ValueError("Timeout must be greater then zero")

        self.timeout = timeout

    @property
    def provider_name(self)-> str:
        return "openai"

    async def generate(self, request : LLMRequest, api_key : str) -> LLMResponse:

        if not api_key or not api_key.strip():
            raise LLMAuthenticationError(
                "Openai api key is missing."
            )

        for message in request.messages:
            if message.role == "tool":
                raise LLMProviderError(
                    "Tool messages are not supported yet. "
                    "Tool-call support will be added in a later step."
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
            "max_completion_tokens": request.max_tokens,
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
                    json = payload,
                )

        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                "OpenAI request timed out."
            ) from exc

        except httpx.RequestError as exc:
            raise LLMProviderUnavailableError(
                "Could not connect to OpenAI."
            ) from exc


        if response.status_code in (401, 403):
            raise LLMAuthenticationError(
                "OpenAI rejected the API key or access."
            )

        if response.status_code == 429:
            raise LLMRateLimitError(
                "OpenAI rate limit exceeded."
            )

        if response.status_code in (408, 504):
            raise LLMTimeoutError(
                "OpenAI request timed out."
            )

        if response.status_code >= 500:
            raise LLMProviderUnavailableError(
                "OpenAI service is temporarily unavailable."
            )

        if response.status_code >= 400:
            try:
                error_data = response.json()
                error_message = (
                    error_data.get("error", {}).get("message")
                    or "OpenAI rejected the request."
                )
            except (ValueError, AttributeError):
                error_message = "OpenAI rejected the request."

            raise LLMProviderError(error_message)

        try:
            data = response.json()

            choice = data["choices"][0]
            message = choice["message"]

            content = message.get("content")

            if not isinstance(content, str):
                raise LLMProviderError(
                    "OpenAI returned an empty or unsupported response."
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
                "OpenAI returned an invalid response."
            ) from exc

        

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


class GoogleProvider(BaseLLMProvider):
    """
    Google Gemini generateContent API adapter.

    API keys are passed per request and never stored
    inside this provider instance.
    """

    BASE_URL = (
        "https://generativelanguage.googleapis.com/v1beta/models"
    )

    def __init__(self, timeout: float = 60.0):
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero.")

        self.timeout = timeout

    @property
    def provider_name(self) -> str:
        return "google"

    async def generate(
        self,
        request: LLMRequest,
        api_key: str,
    ) -> LLMResponse:

        if not api_key or not api_key.strip():
            raise LLMAuthenticationError(
                "Google API key is missing."
            )

        system_instruction = None
        contents = []

        for message in request.messages:
            if message.role == "tool":
                raise LLMProviderError(
                    "Tool messages are not supported yet."
                )

            if message.role == "system":
                if system_instruction is None:
                    system_instruction = []
                system_instruction.append(message.content)
                continue

            role = (
                "model"
                if message.role == "assistant"
                else "user"
            )

            contents.append({
                "role": role,
                "parts": [{"text": message.content}],
            })

        if not contents:
            raise LLMProviderError(
                "At least one user or assistant message is required."
            )

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_tokens,
            },
        }

        if system_instruction:
            payload["systemInstruction"] = {
                "parts": [
                    {"text": "\n".join(system_instruction)}
                ]
            }

        url = (
            f"{self.BASE_URL}/"
            f"{request.model}:generateContent"
        )

        headers = {
            "x-goog-api-key": api_key.strip(),
            "Content-Type": "application/json",
        }

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout
            ) as client:
                response = await client.post(
                    url,
                    headers=headers,
                    json=payload,
                )

        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                "Google Gemini request timed out."
            ) from exc

        except httpx.RequestError as exc:
            raise LLMProviderUnavailableError(
                "Could not connect to Google Gemini."
            ) from exc

        if response.status_code in (401, 403):
            raise LLMAuthenticationError(
                "Google rejected the API key or access."
            )

        if response.status_code == 429:
            raise LLMRateLimitError(
                "Google Gemini rate limit exceeded."
            )

        if response.status_code in (408, 504):
            raise LLMTimeoutError(
                "Google Gemini request timed out."
            )

        if response.status_code >= 500:
            raise LLMProviderUnavailableError(
                "Google Gemini service is temporarily unavailable."
            )

        if response.status_code >= 400:
            try:
                error_data = response.json()
                error_message = (
                    error_data.get("error", {}).get("message")
                    or "Google Gemini rejected the request."
                )
            except (ValueError, AttributeError):
                error_message = (
                    "Google Gemini rejected the request."
                )

            raise LLMProviderError(error_message)

        try:
            data = response.json()

            candidates = data.get("candidates") or []

            if not candidates:
                raise LLMProviderError(
                    "Google Gemini returned no response candidates."
                )

            candidate = candidates[0]
            parts = (
                candidate.get("content", {}).get("parts", [])
            )

            content = "".join(
                part["text"]
                for part in parts
                if isinstance(part.get("text"), str)
            )

            if not content:
                raise LLMProviderError(
                    "Google Gemini returned an empty response."
                )

            usage = data.get("usageMetadata") or {}

            return LLMResponse(
                content=content,
                provider=self.provider_name,
                model=request.model,
                input_tokens=usage.get("promptTokenCount"),
                output_tokens=usage.get("candidatesTokenCount"),
                finish_reason=candidate.get("finishReason"),
            )

        except LLMProviderError:
            raise

        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(
                "Google Gemini returned an invalid response."
            ) from exc

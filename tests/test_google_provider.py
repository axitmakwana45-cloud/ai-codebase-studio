from types import SimpleNamespace

import pytest

from app.services.ai.providers.base import LLMMessage, LLMRequest
from app.services.ai.providers.google_provider import GoogleProvider


class FakeClient:
    response_data = {}
    status_code = 200
    last_request = None

    def __init__(self, timeout):
        self.timeout = timeout

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, *, headers, json):
        type(self).last_request = (url, headers, json)
        return SimpleNamespace(
            status_code=self.status_code,
            json=lambda: self.response_data,
        )


@pytest.mark.asyncio
async def test_google_request_and_response_mapping(monkeypatch):
    FakeClient.status_code = 200
    FakeClient.response_data = {
        "candidates": [{
            "content": {
                "parts": [{"text": "hello "}, {"text": "world"}],
            },
            "finishReason": "STOP",
        }],
        "usageMetadata": {
            "promptTokenCount": 11,
            "candidatesTokenCount": 6,
        },
    }
    monkeypatch.setattr(
        "app.services.ai.providers.google_provider.httpx.AsyncClient",
        FakeClient,
    )

    response = await GoogleProvider().generate(
        LLMRequest(
            model="gemini-test",
            messages=(
                LLMMessage(role="system", content="rules"),
                LLMMessage(role="user", content="question"),
                LLMMessage(role="assistant", content="prior answer"),
            ),
        ),
        api_key=" secret ",
    )

    url, headers, payload = FakeClient.last_request
    assert url.endswith("/gemini-test:generateContent")
    assert headers["x-goog-api-key"] == "secret"
    assert payload["systemInstruction"]["parts"] == [{"text": "rules"}]
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "question"}]},
        {"role": "model", "parts": [{"text": "prior answer"}]},
    ]
    assert response.content == "hello world"
    assert response.provider == "google"
    assert response.input_tokens == 11
    assert response.output_tokens == 6


@pytest.mark.asyncio
async def test_google_rejects_empty_response(monkeypatch):
    from app.services.ai.providers.base import LLMProviderError

    FakeClient.status_code = 200
    FakeClient.response_data = {"candidates": []}
    monkeypatch.setattr(
        "app.services.ai.providers.google_provider.httpx.AsyncClient",
        FakeClient,
    )

    with pytest.raises(LLMProviderError, match="no response candidates"):
        await GoogleProvider().generate(
            LLMRequest(
                model="gemini-test",
                messages=(LLMMessage(role="user", content="question"),),
            ),
            api_key="secret",
        )

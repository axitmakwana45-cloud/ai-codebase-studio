from types import SimpleNamespace

import pytest

from app.services.ai.providers.base import LLMMessage, LLMRequest
from app.services.ai.providers.groq_provider import GroqProvider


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
async def test_groq_request_and_response_mapping(monkeypatch):
    FakeClient.status_code = 200
    FakeClient.response_data = {
        "model": "llama-result",
        "choices": [{
            "message": {"content": "answer"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }
    monkeypatch.setattr(
        "app.services.ai.providers.groq_provider.httpx.AsyncClient",
        FakeClient,
    )

    response = await GroqProvider().generate(
        LLMRequest(
            model="llama-model",
            messages=(LLMMessage(role="user", content="question"),),
            max_tokens=50,
        ),
        api_key="secret",
    )

    url, headers, payload = FakeClient.last_request
    assert url == GroqProvider.BASE_URL
    assert headers["Authorization"] == "Bearer secret"
    assert payload["model"] == "llama-model"
    assert payload["max_tokens"] == 50
    assert response.content == "answer"
    assert response.provider == "groq"
    assert response.input_tokens == 7
    assert response.output_tokens == 3


@pytest.mark.asyncio
async def test_groq_maps_rate_limit(monkeypatch):
    from app.services.ai.providers.base import LLMRateLimitError

    FakeClient.status_code = 429
    monkeypatch.setattr(
        "app.services.ai.providers.groq_provider.httpx.AsyncClient",
        FakeClient,
    )

    with pytest.raises(LLMRateLimitError):
        await GroqProvider().generate(
            LLMRequest(
                model="llama-model",
                messages=(LLMMessage(role="user", content="question"),),
            ),
            api_key="secret",
        )

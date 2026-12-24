from types import SimpleNamespace

import pytest

from app.services.ai.providers.anthropic_provider import AnthropicProvider
from app.services.ai.providers.base import LLMMessage, LLMRequest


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
async def test_anthropic_request_and_response_mapping(monkeypatch):
    FakeClient.status_code = 200
    FakeClient.response_data = {
        "model": "claude-result",
        "content": [
            {"type": "text", "text": "first "},
            {"type": "tool_use", "id": "ignored"},
            {"type": "text", "text": "second"},
        ],
        "usage": {"input_tokens": 10, "output_tokens": 5},
        "stop_reason": "end_turn",
    }
    monkeypatch.setattr(
        "app.services.ai.providers.anthropic_provider.httpx.AsyncClient",
        FakeClient,
    )

    response = await AnthropicProvider().generate(
        LLMRequest(
            model="claude-model",
            messages=(
                LLMMessage(role="system", content="rules"),
                LLMMessage(role="user", content="question"),
            ),
        ),
        api_key=" secret ",
    )

    url, headers, payload = FakeClient.last_request
    assert url == AnthropicProvider.BASE_URL
    assert headers["x-api-key"] == "secret"
    assert payload["system"] == "rules"
    assert payload["messages"] == [{
        "role": "user",
        "content": "question",
    }]
    assert response.content == "first second"
    assert response.provider == "anthropic"
    assert response.input_tokens == 10
    assert response.output_tokens == 5


@pytest.mark.asyncio
async def test_anthropic_rejects_system_only_request():
    from app.services.ai.providers.base import LLMProviderError

    with pytest.raises(LLMProviderError, match="user or assistant"):
        await AnthropicProvider().generate(
            LLMRequest(
                model="claude-model",
                messages=(LLMMessage(role="system", content="rules"),),
            ),
            api_key="key",
        )

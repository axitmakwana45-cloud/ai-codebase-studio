from types import SimpleNamespace

import pytest

from app.services.ai.providers.base import LLMMessage, LLMRequest
from app.services.ai.providers.openai_provider import OpenAIProvider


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
async def test_openai_request_and_response_mapping(monkeypatch):
    FakeClient.status_code = 200
    FakeClient.response_data = {
        "model": "actual-model",
        "choices": [{
            "message": {"content": "answer"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 12, "completion_tokens": 4},
    }
    monkeypatch.setattr(
        "app.services.ai.providers.openai_provider.httpx.AsyncClient",
        FakeClient,
    )

    response = await OpenAIProvider(timeout=3).generate(
        LLMRequest(
            model="chosen-model",
            messages=(LLMMessage(role="user", content="question"),),
        ),
        api_key=" secret ",
    )

    url, headers, payload = FakeClient.last_request
    assert url == OpenAIProvider.BASE_URL
    assert headers["Authorization"] == "Bearer secret"
    assert payload["model"] == "chosen-model"
    assert payload["messages"] == [{"role": "user", "content": "question"}]
    assert response.content == "answer"
    assert response.model == "actual-model"
    assert response.input_tokens == 12
    assert response.output_tokens == 4


@pytest.mark.asyncio
async def test_openai_maps_authentication_error(monkeypatch):
    from app.services.ai.providers.base import LLMAuthenticationError

    FakeClient.status_code = 401
    monkeypatch.setattr(
        "app.services.ai.providers.openai_provider.httpx.AsyncClient",
        FakeClient,
    )

    with pytest.raises(LLMAuthenticationError):
        await OpenAIProvider().generate(
            LLMRequest(
                model="model",
                messages=(LLMMessage(role="user", content="question"),),
            ),
            api_key="bad-key",
        )

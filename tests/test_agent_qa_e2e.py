from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.agent_chat import router
from app.db.session import get_db
from app.schemas.rag import ContextBuildResponse, ContextSource
from app.services.agent.context_builder import AgentContextBuilder
from app.services.agent.conversation_service import ConversationService
from app.services.agent.memory_service import MemoryContext
from app.services.agent.message_service import MessageService
from app.services.agent.prompt_builder import QAPromptBuilder
from app.services.agent.qa_service import (
    AgentQAService,
    get_agent_qa_service,
)
from app.services.agent.retrieval_service import AgentRetrievalResult
from app.services.ai.providers.base import LLMMessage, LLMResponse


def make_retrieval(conversation_id, question, memory):
    source = ContextSource(
        source_id="source_1",
        chunk_id=uuid4(),
        file_path="app/auth.py",
        language="python",
        symbol_name="authenticate",
        start_line=10,
        end_line=18,
        score=0.95,
        commit_sha="a" * 40,
    )
    return AgentRetrievalResult(
        conversation_id=conversation_id,
        repository_id=14,
        question=question,
        retrieval_query=question,
        indexed_commit_sha="a" * 40,
        memory=memory,
        context=ContextBuildResponse(
            context=(
                "[Source: source_1]\n"
                "File: app/auth.py\n"
                "Lines: 10-18\n"
                "def authenticate(): return True"
            ),
            sources=[source],
            chunks_included=1,
            context_truncated=False,
        ),
        revision_filter_applied=True,
    )


def test_authenticated_chat_follow_up_and_history_workflow(monkeypatch):
    conversation_id = uuid4()
    now = datetime.now(timezone.utc)
    conversation = SimpleNamespace(
        id=conversation_id,
        user_id=5,
        repository_id=14,
        title="Authentication",
        status="active",
        created_at=now,
        updated_at=now,
    )
    db = MagicMock()
    db.begin_nested.return_value = nullcontext()
    messages = []
    message_counter = 0

    def store_message(*, role, content, metadata=None, **kwargs):
        nonlocal message_counter
        message_counter += 1
        message = SimpleNamespace(
            id=uuid4(),
            conversation_id=conversation_id,
            role=role,
            content=content,
            message_metadata=metadata,
            created_at=now.replace(
                microsecond=message_counter
            ),
        )
        messages.append(message)
        return message

    monkeypatch.setattr(
        ConversationService,
        "create_conversation",
        MagicMock(return_value=conversation),
    )
    monkeypatch.setattr(
        ConversationService,
        "get_active_conversation",
        MagicMock(return_value=conversation),
    )
    monkeypatch.setattr(
        ConversationService,
        "get_conversation",
        MagicMock(return_value=conversation),
    )
    monkeypatch.setattr(
        MessageService,
        "add_user_message",
        MagicMock(
            side_effect=lambda *args, **kwargs: store_message(
                role="user",
                content=kwargs["content"],
            )
        ),
    )
    monkeypatch.setattr(
        MessageService,
        "add_assistant_message",
        MagicMock(
            side_effect=lambda *args, **kwargs: store_message(
                role="assistant",
                content=kwargs["content"],
                metadata=kwargs["metadata"],
            )
        ),
    )

    memory_empty = MemoryContext(
        conversation_id=conversation_id,
        messages=(),
        message_count=0,
        estimated_tokens=0,
        truncated=False,
    )
    memory_follow_up = MemoryContext(
        conversation_id=conversation_id,
        messages=(
            LLMMessage(role="user", content="What handles login?"),
            LLMMessage(
                role="assistant",
                content="The authenticate function handles login [source_1].",
            ),
        ),
        message_count=2,
        estimated_tokens=30,
        truncated=False,
    )
    retrieval = MagicMock()
    retrieval.retrieve = AsyncMock(
        side_effect=[
            make_retrieval(
                conversation_id,
                "What handles login?",
                memory_empty,
            ),
            make_retrieval(
                conversation_id,
                "How does the callback work?",
                memory_follow_up,
            ),
        ]
    )
    gateway = MagicMock()
    gateway.generate = AsyncMock(
        side_effect=[
            LLMResponse(
                content=(
                    "The authenticate function handles login [source_1]."
                ),
                provider="openai",
                model="test-model",
                input_tokens=80,
                output_tokens=15,
            ),
            LLMResponse(
                content="The callback is defined in this source [source_1].",
                provider="openai",
                model="test-model",
                input_tokens=95,
                output_tokens=17,
            ),
        ]
    )
    qa_service = AgentQAService(
        retrieval_service=retrieval,
        context_builder=AgentContextBuilder(),
        prompt_builder=QAPromptBuilder(),
        llm_gateway=gateway,
    )

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=5)
    app.dependency_overrides[
        get_agent_qa_service
    ] = lambda: qa_service

    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/agent/conversations",
                json={
                    "repository_id": 14,
                    "title": "Authentication",
                },
            )
            first = client.post(
                f"/api/v1/agent/conversations/{conversation_id}/ask",
                json={"question": "What handles login?"},
            )
            follow_up = client.post(
                f"/api/v1/agent/conversations/{conversation_id}/ask",
                json={"question": "How does the callback work?"},
            )
            db.scalars.return_value.all.return_value = messages
            history = client.get(
                f"/api/v1/agent/conversations/{conversation_id}/messages"
            )
    finally:
        app.dependency_overrides.clear()

    assert created.status_code == 201
    assert first.status_code == 200
    assert follow_up.status_code == 200
    assert follow_up.json()["cited_source_ids"] == ["source_1"]
    assert history.status_code == 200
    assert [item["role"] for item in history.json()["items"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]

    follow_up_prompt = gateway.generate.await_args_list[1].kwargs["messages"]
    assert any(
        "What handles login?" in message.content
        for message in follow_up_prompt
    )
    assert any(
        "authenticate function handles login" in message.content
        for message in follow_up_prompt
    )

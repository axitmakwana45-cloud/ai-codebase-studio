from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.db.session import get_db

from app.api.v1.agent_chat import (
    router,
    build_public_message_metadata,
)

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
    ConversationRepositoryNotFoundError,
    ConversationArchivedError,
    ConversationHasActiveTasksError,
)

from app.services.agent.qa_service import (
    AgentQAResult,
    InvalidAgentQAResponseError,
    get_agent_qa_service,
)

from app.services.agent.context_assessment_service import (
    ContextAssessment,
)

from app.services.ai.llm_gateway import (
    AIModelNotConfiguredError,
)

from app.services.ai.providers.base import (
    LLMTimeoutError,
    LLMRateLimitError,
    LLMProviderUnavailableError,
    LLMAuthenticationError,
)


BASE_URL = "/api/v1/agent"

USER_ID = 1
REPOSITORY_ID = 10

QUESTION = "How does authentication work?"


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def conversation():

    now = datetime.now(timezone.utc)

    return SimpleNamespace(
        id=uuid4(),
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        title="Authentication",
        status="active",
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def db():

    return MagicMock()


@pytest.fixture
def qa_result(conversation):

    return AgentQAResult(
        conversation_id=conversation.id,
        repository_id=REPOSITORY_ID,

        user_message_id=uuid4(),
        assistant_message_id=uuid4(),

        question=QUESTION,

        answer=(
            "Repository evidence is unavailable."
        ),

        provider="openai",
        model="gpt-4o-mini",

        indexed_commit_sha="a" * 40,

        available_sources=(),

        input_tokens=100,
        output_tokens=20,
        estimated_input_tokens=120,

        finish_reason="stop",

        has_repository_context=False,
        context_truncated=False,
        revision_filter_applied=True,

        cited_sources=(),
        citation_validation_status="no_context",

        context_assessment=ContextAssessment(
            status="unavailable",
            source_count=0,
            repository_context_truncated=False,
            conversation_memory_truncated=False,
            revision_filter_applied=True,
        ),
    )


@pytest.fixture
def qa_service(qa_result):

    service = MagicMock()

    service.ask = AsyncMock(
        return_value=qa_result,
    )

    return service


@pytest.fixture
def dependencies(
    monkeypatch,
    conversation,
):

    create = MagicMock(
        return_value=conversation,
    )

    get = MagicMock(
        return_value=conversation,
    )

    list_conversations = MagicMock(
        return_value=[conversation],
    )

    update = MagicMock(
        return_value=conversation,
    )

    archive = MagicMock(
        return_value=conversation,
    )

    restore = MagicMock(
        return_value=conversation,
    )

    delete = MagicMock(
        return_value=True,
    )

    monkeypatch.setattr(
        ConversationService,
        "create_conversation",
        create,
    )

    monkeypatch.setattr(
        ConversationService,
        "get_conversation",
        get,
    )

    monkeypatch.setattr(
        ConversationService,
        "list_conversations",
        list_conversations,
    )

    monkeypatch.setattr(
        ConversationService,
        "update_conversation_title",
        update,
    )

    monkeypatch.setattr(
        ConversationService,
        "archive_conversation",
        archive,
    )

    monkeypatch.setattr(
        ConversationService,
        "restore_conversation",
        restore,
    )

    monkeypatch.setattr(
        ConversationService,
        "delete_conversation",
        delete,
    )

    return SimpleNamespace(
        create=create,
        get=get,
        list=list_conversations,
        update=update,
        archive=archive,
        restore=restore,
        delete=delete,
    )


@pytest.fixture
def client(
    db,
    qa_service,
    dependencies,
):

    app = FastAPI()

    app.include_router(
        router,
        prefix="/api/v1",
    )

    app.dependency_overrides[get_db] = (
        lambda: db
    )

    app.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(id=USER_ID)
    )

    app.dependency_overrides[
        get_agent_qa_service
    ] = lambda: qa_service

    with TestClient(app) as test_client:

        yield test_client

    app.dependency_overrides.clear()


# ==========================================
# Create conversation tests
# ==========================================

def test_create_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    response = client.post(
        f"{BASE_URL}/conversations",
        json={
            "repository_id": REPOSITORY_ID,
            "title": "Authentication",
        },
    )

    assert response.status_code == 201

    assert response.json()["id"] == str(
        conversation.id
    )

    dependencies.create.assert_called_once_with(
        db,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        title="Authentication",
    )

    db.commit.assert_called_once()


def test_create_repository_not_found(
    client,
    db,
    dependencies,
):

    dependencies.create.side_effect = (
        ConversationRepositoryNotFoundError()
    )

    response = client.post(
        f"{BASE_URL}/conversations",
        json={
            "repository_id": 999,
        },
    )

    assert response.status_code == 404

    db.rollback.assert_called_once()

    db.commit.assert_not_called()


def test_create_rejects_user_id(
    client,
    dependencies,
):

    response = client.post(
        f"{BASE_URL}/conversations",
        json={
            "repository_id": REPOSITORY_ID,
            "user_id": 999,
        },
    )

    assert response.status_code == 422

    dependencies.create.assert_not_called()


# ==========================================
# List conversation tests
# ==========================================

def test_list_conversations(
    client,
    db,
    dependencies,
):

    response = client.get(
        f"{BASE_URL}/conversations",
        params={
            "repository_id": REPOSITORY_ID,
            "limit": 20,
            "offset": 0,
        },
    )

    assert response.status_code == 200

    payload = response.json()

    assert payload["count"] == 1

    assert len(payload["items"]) == 1

    dependencies.list.assert_called_once_with(
        db,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        status=None,
        limit=20,
        offset=0,
    )

    db.commit.assert_not_called()


def test_list_archived_conversations(
    client,
    db,
    dependencies,
):

    response = client.get(
        f"{BASE_URL}/conversations",
        params={
            "repository_id": REPOSITORY_ID,
            "status": "archived",
        },
    )

    assert response.status_code == 200

    assert (
        dependencies.list.call_args.kwargs["status"]
        == "archived"
    )


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"repository_id": 0},
        {"repository_id": 1, "limit": 101},
        {"repository_id": 1, "limit": 0},
        {"repository_id": 1, "offset": -1},
        {"repository_id": 1, "status": "invalid"},
    ],
)
def test_invalid_conversation_filters(
    client,
    dependencies,
    params,
):

    response = client.get(
        f"{BASE_URL}/conversations",
        params=params,
    )

    assert response.status_code == 422

    dependencies.list.assert_not_called()


# ==========================================
# Get conversation tests
# ==========================================

def test_get_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    response = client.get(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}"
    )

    assert response.status_code == 200

    dependencies.get.assert_called_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
    )


def test_conversation_not_found(
    client,
    dependencies,
):

    dependencies.get.side_effect = (
        ConversationNotFoundError()
    )

    response = client.get(
        f"{BASE_URL}/conversations/{uuid4()}"
    )

    assert response.status_code == 404


def test_invalid_conversation_uuid(
    client,
    dependencies,
):

    response = client.get(
        f"{BASE_URL}/conversations/invalid-id"
    )

    assert response.status_code == 422

    dependencies.get.assert_not_called()


# ==========================================
# Update conversation tests
# ==========================================

def test_update_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    conversation.title = "Updated title"

    response = client.patch(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}",
        json={
            "title": "Updated title",
        },
    )

    assert response.status_code == 200

    assert response.json()["title"] == (
        "Updated title"
    )

    dependencies.update.assert_called_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
        title="Updated title",
    )

    db.commit.assert_called_once()


# ==========================================
# Archive and restore tests
# ==========================================

def test_archive_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    conversation.status = "archived"

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/archive"
    )

    assert response.status_code == 200

    assert response.json()["status"] == "archived"

    dependencies.archive.assert_called_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
    )

    db.commit.assert_called_once()


def test_restore_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/restore"
    )

    assert response.status_code == 200

    assert response.json()["status"] == "active"

    dependencies.restore.assert_called_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
    )

    db.commit.assert_called_once()


# ==========================================
# Delete conversation tests
# ==========================================

def test_delete_conversation(
    client,
    db,
    dependencies,
    conversation,
):

    response = client.delete(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}"
    )

    assert response.status_code == 200

    assert response.json()["deleted"] is True

    dependencies.delete.assert_called_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
    )

    db.commit.assert_called_once()


def test_delete_with_active_tasks(
    client,
    db,
    dependencies,
    conversation,
):

    dependencies.delete.side_effect = (
        ConversationHasActiveTasksError()
    )

    response = client.delete(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}"
    )

    assert response.status_code == 409

    db.rollback.assert_called_once()

    db.commit.assert_not_called()


# ==========================================
# Message history tests
# ==========================================

def test_list_messages(
    client,
    db,
    conversation,
):

    message = SimpleNamespace(
        id=uuid4(),

        conversation_id=conversation.id,

        role="user",

        content=QUESTION,

        message_metadata=None,

        created_at=datetime.now(timezone.utc),
    )

    db.scalars.return_value.all.return_value = [
        message,
    ]

    response = client.get(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/messages"
    )

    assert response.status_code == 200

    payload = response.json()

    assert payload["count"] == 1

    assert payload["items"][0]["content"] == (
        QUESTION
    )

    assert payload["items"][0]["role"] == "user"

    db.commit.assert_not_called()


def test_message_history_ownership(
    client,
    db,
    dependencies,
    conversation,
):

    dependencies.get.side_effect = (
        ConversationNotFoundError()
    )

    response = client.get(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/messages"
    )

    assert response.status_code == 404

    db.scalars.assert_not_called()


def test_message_history_pagination(
    client,
    db,
    conversation,
):

    db.scalars.return_value.all.return_value = []

    response = client.get(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/messages",
        params={
            "limit": 10,
            "offset": 20,
        },
    )

    assert response.status_code == 200

    assert response.json()["limit"] == 10

    assert response.json()["offset"] == 20

    assert response.json()["count"] == 0


def test_message_history_query_filters_roles(
    client,
    db,
    conversation,
):

    db.scalars.return_value.all.return_value = []

    response = client.get(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/messages"
    )

    assert response.status_code == 200

    statement = db.scalars.call_args.args[0]

    compiled = statement.compile()

    assert "role IN" in str(compiled)

    assert any(
        value == ["user", "assistant"]
        for value in compiled.params.values()
    )


# ==========================================
# Metadata security tests
# ==========================================

def test_public_metadata_filters_private_fields():

    metadata = {
        "type": "codebase_qa",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "api_key": "fake-secret",
        "system_prompt": "Internal instructions",
        "raw_provider_response": {
            "private": "internal",
        },
    }

    result = build_public_message_metadata(
        metadata
    )

    assert result["provider"] == "openai"

    assert "api_key" not in result

    assert "system_prompt" not in result

    assert "raw_provider_response" not in result


def test_non_qa_metadata_hidden():

    result = build_public_message_metadata({
        "type": "internal_tool",
        "tool_arguments": {
            "secret": "fake-secret",
        },
    })

    assert result is None


def test_nested_usage_metadata_filtered():

    result = build_public_message_metadata({
        "type": "codebase_qa",

        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "estimated_input_tokens": 120,
            "api_key": "fake-secret",
        },
    })

    assert result["usage"]["total_tokens"] == 120

    assert "api_key" not in result["usage"]


# ==========================================
# Ask endpoint tests
# ==========================================

def test_ask_repository_question(
    client,
    db,
    qa_service,
    conversation,
):

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/ask",
        json={
            "question": QUESTION,
        },
    )

    assert response.status_code == 200

    payload = response.json()

    assert payload["question"] == QUESTION

    assert payload["provider"] == "openai"

    assert payload["usage"]["total_tokens"] == 120

    assert (
        payload["context_assessment"]["status"]
        == "unavailable"
    )

    qa_service.ask.assert_awaited_once_with(
        db,
        user_id=USER_ID,
        conversation_id=conversation.id,
        question=QUESTION,
    )

    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "question",
    [
        "",
        "   ",
        "Invalid\x00question",
        "a" * 2001,
        None,
    ],
)
def test_ask_invalid_question(
    client,
    qa_service,
    conversation,
    question,
):

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/ask",
        json={
            "question": question,
        },
    )

    assert response.status_code == 422

    qa_service.ask.assert_not_awaited()


@pytest.mark.parametrize(
    "field,value",
    [
        ("user_id", 999),
        ("provider", "groq"),
        ("model", "another-model"),
        ("api_key", "fake-secret"),
    ],
)
def test_ask_rejects_overrides(
    client,
    qa_service,
    conversation,
    field,
    value,
):

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/ask",
        json={
            "question": QUESTION,
            field: value,
        },
    )

    assert response.status_code == 422

    qa_service.ask.assert_not_awaited()


# ==========================================
# Ask exception handling
# ==========================================

@pytest.mark.parametrize(
    "exception_class,expected_status",
    [
        (ConversationNotFoundError, 404),
        (ConversationArchivedError, 409),
        (AIModelNotConfiguredError, 409),
        (LLMAuthenticationError, 422),
        (LLMRateLimitError, 429),
        (InvalidAgentQAResponseError, 502),
        (LLMProviderUnavailableError, 503),
        (LLMTimeoutError, 504),
    ],
)
def test_ask_exception_mapping(
    client,
    db,
    qa_service,
    conversation,
    exception_class,
    expected_status,
):

    qa_service.ask.side_effect = exception_class(
        "Internal error details"
    )

    response = client.post(
        f"{BASE_URL}/conversations/"
        f"{conversation.id}/ask",
        json={
            "question": QUESTION,
        },
    )

    assert response.status_code == expected_status

    assert "Internal error details" not in (
        response.text
    )

    db.rollback.assert_called_once()

    db.commit.assert_not_called()


# ==========================================
# Authentication dependency test
# ==========================================

def test_authentication_dependency_required(
    client,
    dependencies,
):

    from fastapi import HTTPException

    def reject_authentication():

        raise HTTPException(
            status_code=401,
            detail="Not authenticated.",
        )

    client.app.dependency_overrides[
        get_current_user
    ] = reject_authentication

    response = client.post(
        f"{BASE_URL}/conversations",
        json={
            "repository_id": REPOSITORY_ID,
        },
    )

    assert response.status_code == 401

    dependencies.create.assert_not_called()
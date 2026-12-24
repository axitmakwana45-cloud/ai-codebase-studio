from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import select

import app.models

from app.models.user import Usermodel
from app.models.repository import Repository
from app.models.agent_message import AgentMessage

from app.schemas.rag import (
    ContextBuildResponse,
    ContextSource,
)

from app.services.agent.memory_service import (
    MemoryContext,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalResult,
)

from app.services.agent.context_builder import (
    AgentContextBuilder,
)

from app.services.agent.prompt_builder import (
    QAPromptBuilder,
)

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
    ConversationArchivedError,
)

from app.services.agent.message_service import (
    MessageService,
)

from app.services.ai.providers.base import (
    LLMResponse,
    LLMTimeoutError,
)

from app.services.agent.qa_service import (
    AgentQAService,
    AgentQAResult,
    InvalidAgentQARequestError,
    InvalidAgentQAResponseError,
)


COMMIT_SHA = "a" * 40

QUESTION = "How does authentication work?"


# ==========================================
# Unit test fixtures
# ==========================================

@pytest.fixture
def conversation_id():

    return uuid4()


@pytest.fixture
def db():
    """
    Mock database session for unit tests.
    """

    session = MagicMock()

    session.begin_nested.return_value = nullcontext()

    return session


@pytest.fixture
def source():

    return ContextSource(
        source_id="source_1",
        chunk_id=uuid4(),
        file_path="app/auth.py",
        language="python",
        symbol_name="authenticate",
        start_line=10,
        end_line=20,
        score=0.95,
        commit_sha=COMMIT_SHA,
    )


@pytest.fixture
def retrieval(conversation_id, source):

    return AgentRetrievalResult(
        conversation_id=conversation_id,
        repository_id=10,
        question=QUESTION,
        retrieval_query=QUESTION,
        indexed_commit_sha=COMMIT_SHA,

        memory=MemoryContext(
            conversation_id=conversation_id,
            messages=(),
            message_count=0,
            estimated_tokens=0,
            truncated=False,
        ),

        context=ContextBuildResponse(
            context=(
                "[Source: source_1]\n"
                "File: app/auth.py\n"
                "Lines: 10-20\n\n"
                "def authenticate():\n"
                "    return True"
            ),
            sources=[source],
            chunks_included=1,
            context_truncated=False,
        ),

        revision_filter_applied=False,
    )


@pytest.fixture
def llm_response():

    return LLMResponse(
        content=(
            "Authentication is handled by "
            "the authenticate function [source_1]."
        ),
        provider="openai",
        model="gpt-4o-mini",
        input_tokens=500,
        output_tokens=100,
        finish_reason="stop",
    )


@pytest.fixture
def dependencies(
    monkeypatch,
    conversation_id,
    retrieval,
    llm_response,
):

    conversation = SimpleNamespace(
        id=conversation_id,
        repository_id=10,
    )

    user_message = SimpleNamespace(
        id=uuid4(),
    )

    assistant_message = SimpleNamespace(
        id=uuid4(),
    )

    get_conversation = MagicMock(
        return_value=conversation,
    )

    add_user_message = MagicMock(
        return_value=user_message,
    )

    add_assistant_message = MagicMock(
        return_value=assistant_message,
    )

    monkeypatch.setattr(
        ConversationService,
        "get_active_conversation",
        get_conversation,
    )

    monkeypatch.setattr(
        MessageService,
        "add_user_message",
        add_user_message,
    )

    monkeypatch.setattr(
        MessageService,
        "add_assistant_message",
        add_assistant_message,
    )

    retrieval_service = MagicMock()

    retrieval_service.retrieve = AsyncMock(
        return_value=retrieval,
    )

    llm_gateway = MagicMock()

    llm_gateway.generate = AsyncMock(
        return_value=llm_response,
    )

    service = AgentQAService(
        retrieval_service=retrieval_service,
        context_builder=AgentContextBuilder(),
        prompt_builder=QAPromptBuilder(),
        llm_gateway=llm_gateway,
    )

    return SimpleNamespace(
        service=service,
        conversation=conversation,
        user_message=user_message,
        assistant_message=assistant_message,
        get_conversation=get_conversation,
        add_user_message=add_user_message,
        add_assistant_message=add_assistant_message,
        retrieval_service=retrieval_service,
        llm_gateway=llm_gateway,
    )


# ==========================================
# Successful Q&A execution tests
# ==========================================

@pytest.mark.asyncio
async def test_successful_qa(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert isinstance(result, AgentQAResult)

    assert result.repository_id == 10

    assert result.conversation_id == conversation_id

    assert result.question == QUESTION

    assert result.provider == "openai"

    assert result.model == "gpt-4o-mini"

    assert result.has_repository_context is True

    assert result.source_count == 1


@pytest.mark.asyncio
async def test_user_message_persisted(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    dependencies.add_user_message.assert_called_once_with(
        db,
        user_id=1,
        conversation_id=conversation_id,
        content=QUESTION,
    )


@pytest.mark.asyncio
async def test_assistant_message_persisted(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    dependencies.add_assistant_message.assert_called_once()

    kwargs = (
        dependencies.add_assistant_message.call_args.kwargs
    )

    assert kwargs["content"] == result.answer

    assert kwargs["user_id"] == 1

    assert kwargs["conversation_id"] == conversation_id


@pytest.mark.asyncio
async def test_message_ids_returned(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.user_message_id == (
        dependencies.user_message.id
    )

    assert result.assistant_message_id == (
        dependencies.assistant_message.id
    )


@pytest.mark.asyncio
async def test_current_question_excluded_from_memory(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    dependencies.retrieval_service.retrieve.assert_awaited_once_with(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
        exclude_message_id=dependencies.user_message.id,
    )


@pytest.mark.asyncio
async def test_llm_gateway_receives_prompt(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    dependencies.llm_gateway.generate.assert_awaited_once()

    kwargs = (
        dependencies.llm_gateway.generate.call_args.kwargs
    )

    assert kwargs["user_id"] == 1

    assert kwargs["temperature"] == 0.2

    assert kwargs["max_tokens"] == 2048

    assert kwargs["messages"][0].role == "system"

    assert kwargs["messages"][-1].role == "user"

    assert QUESTION in kwargs["messages"][-1].content

    assert "model" not in kwargs

    assert "api_key" not in kwargs


@pytest.mark.asyncio
async def test_token_usage(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.input_tokens == 500

    assert result.output_tokens == 100

    assert result.total_tokens == 600

    assert result.estimated_input_tokens > 0


@pytest.mark.asyncio
async def test_missing_token_usage(
    db,
    dependencies,
    conversation_id,
    llm_response,
):

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            input_tokens=None,
            output_tokens=None,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.input_tokens is None

    assert result.output_tokens is None

    assert result.total_tokens is None


@pytest.mark.asyncio
async def test_response_metadata(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    metadata = (
        dependencies.add_assistant_message
        .call_args.kwargs["metadata"]
    )

    assert metadata["provider"] == "openai"

    assert metadata["model"] == "gpt-4o-mini"

    assert metadata["type"] == "codebase_qa"

    assert metadata["repository_id"] == 10

    assert metadata["indexed_commit_sha"] == COMMIT_SHA

    assert metadata["usage"]["input_tokens"] == 500

    assert metadata["usage"]["output_tokens"] == 100

    # Updated: citation validation is now performed.
    assert metadata["citation_validation_status"] == "valid"
    assert metadata["cited_source_count"] == 1
    assert metadata["available_source_count"] == 1
    assert metadata["cited_source_ids"] == ["source_1"]
    assert metadata["cited_sources"][0]["file_path"] == (
        "app/auth.py"
    )

    assert len(metadata["available_sources"]) == 1

    assert metadata["available_sources"][0]["source_id"] == (
        "source_1"
    )

    assert "api_key" not in metadata


@pytest.mark.asyncio
async def test_question_normalization(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=f"   {QUESTION}   ",
    )

    assert result.question == QUESTION

    dependencies.add_user_message.assert_called_once_with(
        db,
        user_id=1,
        conversation_id=conversation_id,
        content=QUESTION,
    )


# ==========================================
# Request validation tests
# ==========================================

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id",
    [0, -1, True, None],
    ids=[
        "zero",
        "negative",
        "boolean",
        "none",
    ],
)
async def test_invalid_user_id(
    db,
    dependencies,
    conversation_id,
    user_id,
):

    with pytest.raises(InvalidAgentQARequestError):

        await dependencies.service.ask(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_user_message.assert_not_called()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "question",
    [
        "",
        "   ",
        None,
        "invalid\x00question",
        "x" * 2001,
    ],
    ids=[
        "empty",
        "whitespace",
        "none",
        "null_character",
        "too_long",
    ],
)
async def test_invalid_question(
    db,
    dependencies,
    conversation_id,
    question,
):

    with pytest.raises(InvalidAgentQARequestError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=question,
        )

    dependencies.add_user_message.assert_not_called()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_conversation_id(
    db,
    dependencies,
):

    with pytest.raises(InvalidAgentQARequestError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id="invalid",
            question=QUESTION,
        )

    dependencies.add_user_message.assert_not_called()


# ==========================================
# Authorization tests
# ==========================================

@pytest.mark.asyncio
async def test_conversation_not_found(
    db,
    dependencies,
    conversation_id,
):

    dependencies.get_conversation.side_effect = (
        ConversationNotFoundError(
            "Conversation not found."
        )
    )

    with pytest.raises(ConversationNotFoundError):

        await dependencies.service.ask(
            db,
            user_id=2,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_user_message.assert_not_called()

    dependencies.retrieval_service.retrieve.assert_not_awaited()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_conversation_archived(
    db,
    dependencies,
    conversation_id,
):

    dependencies.get_conversation.side_effect = (
        ConversationArchivedError(
            "Conversation is archived."
        )
    )

    with pytest.raises(ConversationArchivedError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_user_message.assert_not_called()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_conversation_lock(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    dependencies.get_conversation.assert_called_once_with(
        db,
        user_id=1,
        conversation_id=conversation_id,
        for_update=True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field",
    [
        "repository_id",
        "conversation_id",
        "question",
    ],
)
async def test_retrieval_scope_mismatch(
    db,
    dependencies,
    conversation_id,
    retrieval,
    field,
):

    values = {
        "repository_id": 999,
        "conversation_id": uuid4(),
        "question": "Different question",
    }

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            **{field: values[field]},
        )
    )

    with pytest.raises(
        InvalidAgentQAResponseError,
        match="Retrieval scope mismatch",
    ):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.llm_gateway.generate.assert_not_awaited()

    dependencies.add_assistant_message.assert_not_called()


# ==========================================
# Failure handling tests
# ==========================================

@pytest.mark.asyncio
async def test_llm_failure(
    db,
    dependencies,
    conversation_id,
):

    dependencies.llm_gateway.generate.side_effect = (
        LLMTimeoutError("Request timed out.")
    )

    with pytest.raises(LLMTimeoutError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
async def test_retrieval_failure(
    db,
    dependencies,
    conversation_id,
):

    dependencies.retrieval_service.retrieve.side_effect = (
        RuntimeError("Retrieval failed.")
    )

    with pytest.raises(RuntimeError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.llm_gateway.generate.assert_not_awaited()

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        "",
        "   ",
        "invalid\x00answer",
        "x" * 100001,
    ],
    ids=[
        "empty",
        "whitespace",
        "null_character",
        "too_long",
    ],
)
async def test_invalid_llm_answer(
    db,
    dependencies,
    conversation_id,
    llm_response,
    content,
):

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=content,
        )
    )

    with pytest.raises(InvalidAgentQAResponseError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_llm_response_type(
    db,
    dependencies,
    conversation_id,
):

    dependencies.llm_gateway.generate.return_value = None

    with pytest.raises(InvalidAgentQAResponseError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("input_tokens", -1),
        ("output_tokens", -1),
        ("input_tokens", True),
        ("output_tokens", 1.5),
    ],
    ids=[
        "negative_input",
        "negative_output",
        "boolean_input",
        "float_output",
    ],
)
async def test_invalid_token_usage(
    db,
    dependencies,
    conversation_id,
    llm_response,
    field,
    value,
):

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            **{field: value},
        )
    )

    with pytest.raises(InvalidAgentQAResponseError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field,value",
    [
        ("provider", ""),
        ("provider", None),
        ("model", ""),
        ("model", "invalid\x00model"),
    ],
    ids=[
        "empty_provider",
        "none_provider",
        "empty_model",
        "invalid_model",
    ],
)
async def test_invalid_provider_or_model(
    db,
    dependencies,
    conversation_id,
    llm_response,
    field,
    value,
):

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            **{field: value},
        )
    )

    with pytest.raises(InvalidAgentQAResponseError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


# ==========================================
# Context handling tests
# ==========================================

@pytest.mark.asyncio
async def test_empty_repository_context(
    db,
    dependencies,
    conversation_id,
    retrieval,
    llm_response,
):

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=ContextBuildResponse(),
        )
    )

    # No sources are available, so the LLM must not
    # produce any [source_N] citation.
    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=(
                "Repository evidence is unavailable. "
                "I cannot verify the implementation."
            ),
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.has_repository_context is False

    assert result.available_sources == ()


@pytest.mark.asyncio
async def test_context_truncation_preserved(
    db,
    dependencies,
    conversation_id,
    retrieval,
):

    context = retrieval.context.model_copy(
        update={
            "context_truncated": True,
        }
    )

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=context,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.context_truncated is True


@pytest.mark.asyncio
async def test_revision_metadata_preserved(
    db,
    dependencies,
    conversation_id,
    retrieval,
):

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            revision_filter_applied=True,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.indexed_commit_sha == COMMIT_SHA

    assert result.revision_filter_applied is True


# ==========================================
# Transaction ownership tests
# ==========================================

@pytest.mark.asyncio
async def test_service_does_not_commit(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    db.commit.assert_not_called()

    db.rollback.assert_not_called()

    db.begin_nested.assert_called_once()


# ==========================================
# PostgreSQL integration fixtures
# ==========================================

@pytest.fixture
def db_owner(db_session):

    unique_id = uuid4().hex

    user = Usermodel(
        github_id=(
            uuid4().int % 2_000_000_000
        ) + 1,

        github_login=f"user_{unique_id}",

        email=f"{unique_id}@example.com",
    )

    db_session.add(user)

    db_session.flush()

    return user


@pytest.fixture
def db_repository(
    db_session,
    db_owner,
):
    """
    Create a valid repository in the test database.

    html_url is required by the Repository model
    and PostgreSQL NOT NULL constraint.
    """

    name = f"repo_{uuid4().hex}"

    repository = Repository(
        user_id=db_owner.id,

        github_repo_id=(
            uuid4().int % (2**63 - 1)
        ),

        owner=db_owner.github_login,

        name=name,

        full_name=f"{db_owner.github_login}/{name}",

        default_branch="main",

        private=True,

        html_url=(
            f"https://github.com/"
            f"{db_owner.github_login}/{name}"
        ),
    )

    db_session.add(repository)

    db_session.flush()

    return repository


@pytest.fixture
def db_conversation(
    db_session,
    db_owner,
    db_repository,
):

    return ConversationService.create_conversation(
        db_session,
        user_id=db_owner.id,
        repository_id=db_repository.id,
    )


@pytest.fixture
def integration_service(
    db_conversation,
    db_repository,
    retrieval,
    llm_response,
):

    actual_retrieval = replace(
        retrieval,

        conversation_id=db_conversation.id,

        repository_id=db_repository.id,

        memory=replace(
            retrieval.memory,
            conversation_id=db_conversation.id,
        ),
    )

    retrieval_service = MagicMock()

    retrieval_service.retrieve = AsyncMock(
        return_value=actual_retrieval,
    )

    llm_gateway = MagicMock()

    llm_gateway.generate = AsyncMock(
        return_value=llm_response,
    )

    return AgentQAService(
        retrieval_service=retrieval_service,
        context_builder=AgentContextBuilder(),
        prompt_builder=QAPromptBuilder(),
        llm_gateway=llm_gateway,
    )


def get_database_messages(
    db_session,
    conversation_id,
):

    return list(
        db_session.scalars(
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id
                == conversation_id
            )
            .order_by(
                AgentMessage.created_at.asc(),
                AgentMessage.id.asc(),
            )
        ).all()
    )


# ==========================================
# PostgreSQL persistence tests
# ==========================================

@pytest.mark.asyncio
async def test_database_message_pair_persisted(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    result = await integration_service.ask(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
        question=QUESTION,
    )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert len(messages) == 2

    messages_by_role = {
        message.role: message
        for message in messages
    }

    assert messages_by_role["user"].id == (
        result.user_message_id
    )

    assert messages_by_role["assistant"].id == (
        result.assistant_message_id
    )

    assert messages_by_role["user"].content == QUESTION

    assert messages_by_role["assistant"].content == (
        result.answer
    )

    metadata = (
        messages_by_role["assistant"].message_metadata
    )

    assert metadata["provider"] == "openai"

    assert metadata["model"] == "gpt-4o-mini"

    # Updated: citation validation is now performed.
    assert metadata["citation_validation_status"] == "valid"
    assert metadata["cited_source_count"] == 1
    assert metadata["available_source_count"] == 1
    assert metadata["cited_source_ids"] == ["source_1"]
    assert metadata["cited_sources"][0]["file_path"] == (
        "app/auth.py"
    )

    assert len(metadata["available_sources"]) == 1


@pytest.mark.asyncio
async def test_database_rollback_on_llm_failure(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    integration_service.llm_gateway.generate.side_effect = (
        LLMTimeoutError("Request timed out.")
    )

    with pytest.raises(LLMTimeoutError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert messages == []


@pytest.mark.asyncio
async def test_database_rollback_on_retrieval_failure(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    integration_service.retrieval_service.retrieve.side_effect = (
        RuntimeError("Retrieval failed.")
    )

    with pytest.raises(RuntimeError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert messages == []

    integration_service.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_database_rollback_on_invalid_answer(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
    llm_response,
):

    integration_service.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content="",
        )
    )

    with pytest.raises(InvalidAgentQAResponseError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert messages == []


@pytest.mark.asyncio
async def test_database_preserve_previous_messages(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    previous_message = MessageService.add_user_message(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
        content="Previous question",
    )

    previous_message_id = previous_message.id

    integration_service.llm_gateway.generate.side_effect = (
        LLMTimeoutError("Request timed out.")
    )

    with pytest.raises(LLMTimeoutError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert len(messages) == 1

    assert messages[0].id == previous_message_id

    assert messages[0].content == "Previous question"


@pytest.mark.asyncio
async def test_database_session_usable_after_failure(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
    llm_response,
):

    integration_service.llm_gateway.generate.side_effect = (
        LLMTimeoutError("Request timed out.")
    )

    with pytest.raises(LLMTimeoutError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    integration_service.llm_gateway.generate.side_effect = None

    integration_service.llm_gateway.generate.return_value = (
        llm_response
    )

    result = await integration_service.ask(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
        question=QUESTION,
    )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert isinstance(result, AgentQAResult)

    assert len(messages) == 2


@pytest.mark.asyncio
async def test_database_archived_conversation_rejected(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    ConversationService.archive_conversation(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
    )

    with pytest.raises(ConversationArchivedError):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert messages == []

    integration_service.llm_gateway.generate.assert_not_awaited()


# ==========================================
# Source reference validation tests
# ==========================================

@pytest.mark.asyncio
async def test_validated_citations_returned(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.citation_validation_status == "valid"

    assert result.available_source_count == 1

    assert result.cited_source_count == 1

    assert result.cited_source_ids == (
        "source_1",
    )

    source = result.cited_sources[0]

    assert source.file_path == "app/auth.py"

    assert source.start_line == 10

    assert source.end_line == 20


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        "Authentication uses JWT [source_99].",
        "Authentication uses JWT [source_abc].",
        "Authentication uses JWT [source_1",
        "Authentication [source_1] [source_99].",
    ],
)
async def test_invalid_citation_rejected(
    db,
    dependencies,
    conversation_id,
    llm_response,
    answer,
):

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=answer,
        )
    )

    with pytest.raises(InvalidAgentQAResponseError):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


@pytest.mark.asyncio
async def test_prompt_source_manifest_mismatch(
    db,
    dependencies,
    conversation_id,
    retrieval,
):
    """
    Ensure that if the prompt builder produces a
    source manifest that does not match the context
    sources, the request fails before calling the LLM.
    """

    class MismatchedPromptBuilder(QAPromptBuilder):
        def build(self, context):
            prompt = super().build(context)
            # Corrupt the manifest to simulate drift.
            return replace(
                prompt,
                source_ids=("source_99",),
            )

    service = AgentQAService(
        retrieval_service=dependencies.retrieval_service,
        context_builder=AgentContextBuilder(),
        prompt_builder=MismatchedPromptBuilder(),
        llm_gateway=dependencies.llm_gateway,
    )

    with pytest.raises(
        InvalidAgentQAResponseError,
        match="Prompt source manifest mismatch",
    ):
        await service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.llm_gateway.generate.assert_not_awaited()


# ==========================================
# Context assessment integration tests
# ==========================================

@pytest.mark.asyncio
async def test_qa_available_context(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.context_status == "available"

    assert result.context_assessment.source_count == 1

    assert result.has_repository_context is True

    assert result.citation_validation_status == "valid"

@pytest.mark.asyncio
async def test_qa_partial_context(
    db,
    dependencies,
    conversation_id,
    retrieval,
):

    updated_context = retrieval.context.model_copy(
        update={
            "context_truncated": True,
        }
    )

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=updated_context,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.context_status == "partial"

    assert result.context_truncated is True

    assert result.has_repository_context is True

    assert (
        result.context_assessment
        .repository_context_truncated
        is True
    )

@pytest.mark.asyncio
async def test_qa_unavailable_context(
    db,
    dependencies,
    conversation_id,
    retrieval,
    llm_response,
):

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=ContextBuildResponse(),
        )
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=(
                "Repository evidence is unavailable. "
                "Please provide the authentication module "
                "and a sanitized error traceback."
            ),
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.context_status == "unavailable"

    assert result.has_repository_context is False

    assert result.context_assessment.source_count == 0

    assert result.available_sources == ()

    assert result.cited_sources == ()

    assert (
        result.citation_validation_status
        == "no_context"
    )

    dependencies.llm_gateway.generate.assert_awaited_once()

@pytest.mark.asyncio
async def test_qa_memory_truncation_independent(
    db,
    dependencies,
    conversation_id,
    retrieval,
):

    updated_memory = replace(
        retrieval.memory,
        truncated=True,
    )

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            memory=updated_memory,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    assert result.context_status == "available"

    assert result.context_truncated is True

    assert (
        result.context_assessment
        .conversation_memory_truncated
        is True
    )

    assert (
        result.context_assessment
        .repository_context_truncated
        is False
    )

@pytest.mark.asyncio
async def test_qa_context_assessment_metadata(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=QUESTION,
    )

    metadata = (
        dependencies.add_assistant_message
        .call_args.kwargs["metadata"]
    )

    assert metadata["context_assessment"] == (
        result.context_assessment.to_metadata()
    )

    assert (
        metadata["context_assessment"]["status"]
        == "available"
    )

    assert (
        metadata["context_assessment"]["source_count"]
        == 1
    )

    # Ensure Phase 6.2.8 metadata is preserved.

    assert metadata["cited_source_count"] == 1

    assert metadata["cited_source_ids"] == [
        "source_1",
    ]

    assert (
        metadata["citation_validation_status"]
        == "valid"
    )
# ==========================================
# Debugging Q&A tests
# ==========================================

@pytest.mark.asyncio
async def test_qa_debugging_question(
    db,
    dependencies,
    conversation_id,
    retrieval,
    llm_response,
):

    question = (
        "Authentication returns HTTP 401. "
        "Why is it failing?"
    )

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            question=question,
            retrieval_query=question,
        )
    )

    answer = (
        "Observed symptom: HTTP 401.\n\n"
        "Confirmed finding: The supplied authenticate "
        "function returns True [source_1].\n\n"
        "Possible cause: Another authentication layer "
        "may be rejecting the request.\n\n"
        "Verification: Inspect the authentication "
        "middleware and sanitized request logs."
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=answer,
        )
    )

    result = await dependencies.service.ask(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question=question,
    )

    assert result.question == question

    assert result.answer == answer

    assert result.context_status == "available"

    assert result.citation_validation_status == "valid"

    assert result.cited_source_count == 1

    dependencies.llm_gateway.generate.assert_awaited_once()

    messages = (
        dependencies.llm_gateway.generate
        .call_args.kwargs["messages"]
    )

    assert "Debugging rules:" in messages[0].content

    assert question in messages[-1].content

@pytest.mark.asyncio
async def test_qa_context_assessment_mismatch(
    db,
    dependencies,
    conversation_id,
    monkeypatch,
):

    original_build = (
        dependencies.service.prompt_builder.build
    )

    def invalid_build(context):

        prompt = original_build(context)

        invalid_assessment = replace(
            prompt.context_assessment,
            source_count=999,
        )

        return replace(
            prompt,
            context_assessment=invalid_assessment,
        )

    monkeypatch.setattr(
        dependencies.service.prompt_builder,
        "build",
        invalid_build,
    )

    with pytest.raises(
        InvalidAgentQAResponseError,
        match="Prompt context assessment mismatch",
    ):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.llm_gateway.generate.assert_not_awaited()

    dependencies.add_assistant_message.assert_not_called()

@pytest.mark.asyncio
async def test_qa_no_context_invalid_citation(
    db,
    dependencies,
    conversation_id,
    retrieval,
    llm_response,
):

    dependencies.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=ContextBuildResponse(),
        )
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=(
                "Authentication fails because of "
                "invalid tokens [source_1]."
            ),
        )
    )

    with pytest.raises(
        InvalidAgentQAResponseError,
        match="source reference validation",
    ):

        await dependencies.service.ask(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question=QUESTION,
        )

    dependencies.add_assistant_message.assert_not_called()


# ==========================================
# PostgreSQL context assessment tests
# ==========================================

@pytest.mark.asyncio
async def test_database_context_assessment_persisted(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
):

    result = await integration_service.ask(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
        question=QUESTION,
    )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert len(messages) == 2

    assistant = next(
        message
        for message in messages
        if message.role == "assistant"
    )

    metadata = assistant.message_metadata

    assert metadata["context_assessment"] == (
        result.context_assessment.to_metadata()
    )

    assert (
        metadata["context_assessment"]["status"]
        == "available"
    )

    assert metadata["cited_source_count"] == 1

@pytest.mark.asyncio
async def test_database_unavailable_context_persisted(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
    llm_response,
):

    retrieval = (
        integration_service.retrieval_service
        .retrieve.return_value
    )

    integration_service.retrieval_service.retrieve.return_value = (
        replace(
            retrieval,
            context=ContextBuildResponse(),
        )
    )

    integration_service.llm_gateway.generate.return_value = (
        replace(
            llm_response,
            content=(
                "Repository evidence is unavailable. "
                "Please provide the relevant source file."
            ),
        )
    )

    result = await integration_service.ask(
        db_session,
        user_id=db_owner.id,
        conversation_id=db_conversation.id,
        question=QUESTION,
    )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert len(messages) == 2

    assistant = next(
        message
        for message in messages
        if message.role == "assistant"
    )

    metadata = assistant.message_metadata

    assert result.context_status == "unavailable"

    assert (
        metadata["context_assessment"]["status"]
        == "unavailable"
    )

    assert (
        metadata["context_assessment"]["source_count"]
        == 0
    )

    assert metadata["available_sources"] == []

    assert metadata["cited_sources"] == []

    assert (
        metadata["citation_validation_status"]
        == "no_context"
    )

@pytest.mark.asyncio
async def test_database_rollback_on_assessment_mismatch(
    db_session,
    db_owner,
    db_conversation,
    integration_service,
    monkeypatch,
):

    original_build = (
        integration_service.prompt_builder.build
    )

    def invalid_build(context):

        prompt = original_build(context)

        assessment = replace(
            prompt.context_assessment,
            source_count=999,
        )

        return replace(
            prompt,
            context_assessment=assessment,
        )

    monkeypatch.setattr(
        integration_service.prompt_builder,
        "build",
        invalid_build,
    )

    with pytest.raises(
        InvalidAgentQAResponseError,
        match="Prompt context assessment mismatch",
    ):

        await integration_service.ask(
            db_session,
            user_id=db_owner.id,
            conversation_id=db_conversation.id,
            question=QUESTION,
        )

    messages = get_database_messages(
        db_session,
        db_conversation.id,
    )

    assert messages == []

    integration_service.llm_gateway.generate.assert_not_awaited()
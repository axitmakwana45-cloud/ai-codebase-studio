from uuid import uuid4
from types import SimpleNamespace

from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

import pytest

from app.schemas.rag import (
    ContextBuildResponse,
    ContextSource,
)

from app.services.agent.memory_service import (
    MemoryContext,
)

from app.services.ai.providers.base import (
    LLMMessage,
)

from app.services.agent.conversation_service import (
    ConversationNotFoundError,
    ConversationArchivedError,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalConfig,
    AgentRetrievalResult,
    AgentRetrievalService,
    InvalidAgentRetrievalError,
    RepositoryNotIndexedError,
    RepositoryIndexBusyError,
    RepositoryRevisionChangedError,
    AgentRetrievalExecutionError,
    get_agent_retrieval_service,
)


MODULE = "app.services.agent.retrieval_service"

COMMIT_SHA = "a" * 40


@pytest.fixture
def conversation_id():
    return uuid4()


@pytest.fixture
def db():

    session = MagicMock()

    indexed_state = SimpleNamespace(
        status="completed",
        indexed_commit_sha=COMMIT_SHA,
    )
    session.scalar.side_effect = [
        None,
        indexed_state,
        None,
        indexed_state,
    ]

    return session


@pytest.fixture
def memory(conversation_id):

    return MemoryContext(
        conversation_id=conversation_id,
        messages=(
            LLMMessage(
                role="user",
                content="Explain authentication",
            ),
            LLMMessage(
                role="assistant",
                content="Authentication answer",
            ),
        ),
        message_count=2,
        estimated_tokens=20,
        truncated=False,
    )


@pytest.fixture
def context_response():

    return ContextBuildResponse(
        context="def authenticate(): pass",
        sources=[
            ContextSource(
                source_id="source_1",
                chunk_id=uuid4(),
                file_path="app/auth.py",
                language="python",
                start_line=1,
                end_line=2,
                score=0.95,
                commit_sha=COMMIT_SHA,
            )
        ],
        chunks_included=1,
        context_truncated=False,
    )


@pytest.fixture
def dependencies(
    conversation_id,
    memory,
    context_response,
):

    with (
        patch(
            f"{MODULE}.ConversationService."
            "get_active_conversation"
        ) as conversation_service,

        patch(
            f"{MODULE}.HybridSearchService"
        ) as hybrid_search,

        patch(
            f"{MODULE}.get_reranker"
        ) as reranker,

        patch(
            f"{MODULE}.RetrievalPipeline"
        ) as pipeline,
    ):

        conversation_service.return_value = (
            SimpleNamespace(
                id=conversation_id,
                repository_id=10,
            )
        )

        memory_service = MagicMock()

        memory_service.build_memory.return_value = (
            memory
        )

        hybrid_search.return_value.close = (
            AsyncMock()
        )

        pipeline.return_value.retrieve = AsyncMock(
            return_value=context_response
        )

        service = AgentRetrievalService(
            memory_service=memory_service,
        )

        yield SimpleNamespace(
            service=service,
            conversation_service=conversation_service,
            memory_service=memory_service,
            hybrid_search=hybrid_search,
            reranker=reranker,
            pipeline=pipeline,
        )


def test_default_configuration():

    config = AgentRetrievalConfig()

    assert config.top_k == 8
    assert config.max_context_chars == 30000
    assert config.strict_revision is False


def test_custom_configuration():

    config = AgentRetrievalConfig(
        top_k=15,
        max_context_chars=50000,
        strict_revision=True,
    )

    assert config.top_k == 15
    assert config.max_context_chars == 50000
    assert config.strict_revision is True


@pytest.mark.parametrize(
    "value",
    [0, -1, 31, True, None, 1.5],
)
def test_invalid_top_k(value):

    with pytest.raises(
        InvalidAgentRetrievalError
    ):
        AgentRetrievalConfig(
            top_k=value
        )


@pytest.mark.parametrize(
    "value",
    [0, -1, 200001, True, None, 1.5],
)
def test_invalid_context_limit(value):

    with pytest.raises(
        InvalidAgentRetrievalError
    ):
        AgentRetrievalConfig(
            max_context_chars=value
        )


@pytest.mark.parametrize(
    "value",
    [1, None, "true"],
)
def test_invalid_strict_revision(value):

    with pytest.raises(
        InvalidAgentRetrievalError
    ):
        AgentRetrievalConfig(
            strict_revision=value
        )


def test_service_factory():

    assert isinstance(
        get_agent_retrieval_service(),
        AgentRetrievalService,
    )

@pytest.mark.asyncio
async def test_successful_retrieval(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Where is it implemented?",
    )

    assert isinstance(
        result,
        AgentRetrievalResult,
    )

    assert result.repository_id == 10
    assert result.conversation_id == conversation_id
    assert result.indexed_commit_sha == COMMIT_SHA
    assert result.has_context is True
    assert result.chunks_included == 1


@pytest.mark.asyncio
async def test_conversation_aware_query(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Where is it implemented?",
    )

    assert (
        "Explain authentication"
        in result.retrieval_query
    )

    assert (
        "Authentication answer"
        not in result.retrieval_query
    )


@pytest.mark.asyncio
async def test_pipeline_receives_repository_scope(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    dependencies.pipeline.return_value.retrieve \
        .assert_awaited_once_with(
            repository_id=10,
            query=result.retrieval_query,
            top_k=8,
            commit_sha=None,
        )


@pytest.mark.asyncio
async def test_strict_revision_filter(
    db,
    dependencies,
    conversation_id,
):

    dependencies.service.config = (
        AgentRetrievalConfig(
            strict_revision=True,
        )
    )

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    assert result.revision_filter_applied is True

    dependencies.pipeline.return_value.retrieve \
        .assert_awaited_once_with(
            repository_id=10,
            query=result.retrieval_query,
            top_k=8,
            commit_sha=COMMIT_SHA,
        )


@pytest.mark.asyncio
async def test_exclude_current_message(
    db,
    dependencies,
    conversation_id,
):

    message_id = uuid4()

    await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
        exclude_message_id=message_id,
    )

    dependencies.memory_service.build_memory \
        .assert_called_once_with(
            db,
            user_id=1,
            conversation_id=conversation_id,
            exclude_message_id=message_id,
        )


@pytest.mark.asyncio
async def test_empty_retrieval(
    db,
    dependencies,
    conversation_id,
):

    dependencies.pipeline.return_value.retrieve \
        .return_value = ContextBuildResponse()

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain unknown function",
    )

    assert result.has_context is False
    assert result.chunks_included == 0
    assert result.context.sources == []


@pytest.mark.asyncio
async def test_hybrid_search_closed(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    dependencies.hybrid_search.return_value.close \
        .assert_awaited_once()


@pytest.mark.asyncio
async def test_successful_retrieval(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Where is it implemented?",
    )

    assert isinstance(
        result,
        AgentRetrievalResult,
    )

    assert result.repository_id == 10
    assert result.conversation_id == conversation_id
    assert result.indexed_commit_sha == COMMIT_SHA
    assert result.has_context is True
    assert result.chunks_included == 1


@pytest.mark.asyncio
async def test_conversation_aware_query(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Where is it implemented?",
    )

    assert (
        "Explain authentication"
        in result.retrieval_query
    )

    assert (
        "Authentication answer"
        not in result.retrieval_query
    )


@pytest.mark.asyncio
async def test_pipeline_receives_repository_scope(
    db,
    dependencies,
    conversation_id,
):

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    dependencies.pipeline.return_value.retrieve \
        .assert_awaited_once_with(
            repository_id=10,
            query=result.retrieval_query,
            top_k=8,
            commit_sha=None,
        )


@pytest.mark.asyncio
async def test_strict_revision_filter(
    db,
    dependencies,
    conversation_id,
):

    dependencies.service.config = (
        AgentRetrievalConfig(
            strict_revision=True,
        )
    )

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    assert result.revision_filter_applied is True

    dependencies.pipeline.return_value.retrieve \
        .assert_awaited_once_with(
            repository_id=10,
            query=result.retrieval_query,
            top_k=8,
            commit_sha=COMMIT_SHA,
        )


@pytest.mark.asyncio
async def test_exclude_current_message(
    db,
    dependencies,
    conversation_id,
):

    message_id = uuid4()

    await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
        exclude_message_id=message_id,
    )

    dependencies.memory_service.build_memory \
        .assert_called_once_with(
            db,
            user_id=1,
            conversation_id=conversation_id,
            exclude_message_id=message_id,
        )


@pytest.mark.asyncio
async def test_empty_retrieval(
    db,
    dependencies,
    conversation_id,
):

    dependencies.pipeline.return_value.retrieve \
        .return_value = ContextBuildResponse()

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain unknown function",
    )

    assert result.has_context is False
    assert result.chunks_included == 0
    assert result.context.sources == []


@pytest.mark.asyncio
async def test_hybrid_search_closed(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    dependencies.hybrid_search.return_value.close \
        .assert_awaited_once()

@pytest.mark.asyncio
async def test_retrieval_failure(
    db,
    dependencies,
    conversation_id,
):

    dependencies.pipeline.return_value.retrieve \
        .side_effect = RuntimeError(
            "Internal Qdrant error"
        )

    with pytest.raises(
        AgentRetrievalExecutionError,
        match="Unable to retrieve repository context",
    ):

        await dependencies.service.retrieve(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question="Explain authentication",
        )

    dependencies.hybrid_search.return_value.close \
        .assert_awaited_once()


@pytest.mark.asyncio
async def test_reranker_initialization_failure(
    db,
    dependencies,
    conversation_id,
):

    dependencies.reranker.side_effect = (
        RuntimeError("Model initialization failed")
    )

    with pytest.raises(
        AgentRetrievalExecutionError
    ):

        await dependencies.service.retrieve(
            db,
            user_id=1,
            conversation_id=conversation_id,
            question="Explain authentication",
        )

    dependencies.hybrid_search.return_value.close \
        .assert_awaited_once()


@pytest.mark.asyncio
async def test_cleanup_failure_does_not_mask_result(
    db,
    dependencies,
    conversation_id,
):

    dependencies.hybrid_search.return_value.close \
        .side_effect = RuntimeError(
            "Close failed"
        )

    result = await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    assert result.has_context is True


@pytest.mark.asyncio
async def test_retrieval_does_not_modify_database(
    db,
    dependencies,
    conversation_id,
):

    await dependencies.service.retrieve(
        db,
        user_id=1,
        conversation_id=conversation_id,
        question="Explain authentication",
    )

    db.commit.assert_not_called()
    db.rollback.assert_not_called()
    db.add.assert_not_called()
    db.delete.assert_not_called()
    db.flush.assert_not_called()
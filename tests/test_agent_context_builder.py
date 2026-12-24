from dataclasses import replace
from uuid import uuid4

import pytest

from app.schemas.rag import (
    ContextBuildResponse,
    ContextSource,
)

from app.services.ai.providers.base import (
    LLMMessage,
)

from app.services.agent.memory_service import (
    MemoryContext,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalResult,
)

from app.services.agent.context_builder import (
    AgentContext,
    AgentContextConfig,
    AgentContextBuilder,
    InvalidAgentContextConfigError,
    InvalidAgentContextError,
    AgentContextBudgetExceededError,
    get_agent_context_builder,
)

COMMIT_SHA = "a" * 40

@pytest.fixture
def builder():

    return AgentContextBuilder()

@pytest.fixture
def conversation_id():

    return uuid4()

@pytest.fixture
def memory(conversation_id):

    messages = (
        LLMMessage(
            role="user",
            content="Explain authentication",
        ),
        LLMMessage(
            role="assistant",
            content="Authentication uses tokens.",
        ),
        LLMMessage(
            role="user",
            content="Explain the login function",
        ),
        LLMMessage(
            role="assistant",
            content="The login function validates users.",
        ),
    )

    return MemoryContext(
        conversation_id=conversation_id,
        messages=messages,
        message_count=len(messages),
        estimated_tokens=100,
        truncated=False,
    )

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
def retrieval(
    conversation_id,
    memory,
    source,
):

    return AgentRetrievalResult(
        conversation_id=conversation_id,
        repository_id=10,
        question="How does authentication work?",
        retrieval_query="Explain authentication",
        indexed_commit_sha=COMMIT_SHA,
        memory=memory,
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
def test_default_configuration():

    config = AgentContextConfig()

    assert config.max_total_tokens == 16000

    assert config.output_reserve_tokens == 2048

    assert config.system_reserve_tokens == 1500

    assert config.max_memory_tokens == 4000

    assert config.max_code_tokens == 10000

    assert config.max_memory_messages == 20

def test_available_input_tokens():

    config = AgentContextConfig()

    assert config.available_input_tokens == 12452

def test_custom_configuration():

    config = AgentContextConfig(
        max_total_tokens=8000,
        output_reserve_tokens=1000,
        system_reserve_tokens=500,
        max_memory_tokens=2000,
        max_code_tokens=4000,
        max_memory_messages=10,
    )

    assert config.available_input_tokens == 6500

@pytest.mark.parametrize(
    "field_name",
    [
        "max_total_tokens",
        "output_reserve_tokens",
        "system_reserve_tokens",
        "max_code_tokens",
        "max_memory_messages",
    ],
)
@pytest.mark.parametrize(
    "value",
    [0, -1, True, None, 1.5],
)
def test_invalid_positive_configuration(
    field_name,
    value,
):

    with pytest.raises(
        InvalidAgentContextConfigError
    ):

        AgentContextConfig(
            **{field_name: value}
        )

@pytest.mark.parametrize(
    "value",
    [-1, True, None, 1.5],
)
def test_invalid_memory_budget(value):

    with pytest.raises(
        InvalidAgentContextConfigError
    ):

        AgentContextConfig(
            max_memory_tokens=value,
        )

def test_zero_memory_budget_allowed():

    config = AgentContextConfig(
        max_memory_tokens=0,
    )

    assert config.max_memory_tokens == 0

def test_reserved_tokens_exceed_total():

    with pytest.raises(
        InvalidAgentContextConfigError
    ):

        AgentContextConfig(
            max_total_tokens=1000,
            output_reserve_tokens=800,
            system_reserve_tokens=500,
        )

def test_build_agent_context(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert isinstance(result, AgentContext)

    assert result.repository_id == 10

    assert result.conversation_id == (
        retrieval.conversation_id
    )

    assert result.question == retrieval.question

    assert result.has_repository_context is True

def test_preserve_source_references(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert result.source_count == 1

    assert result.sources[0].source_id == "source_1"

    assert result.sources[0].file_path == "app/auth.py"

    assert result.sources[0].start_line == 10

    assert result.sources[0].end_line == 20

def test_preserve_repository_context(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert result.repository_context == (
        retrieval.context.context
    )

def test_preserve_memory(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert result.memory_messages == (
        retrieval.memory.messages
    )

    assert result.memory_message_count == 4

def test_preserve_revision(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert result.indexed_commit_sha == COMMIT_SHA

    assert result.revision_filter_applied is False

def test_estimated_total_within_budget(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert (
        result.estimated_total_tokens
        <= result.max_total_tokens
    )

    assert result.remaining_tokens >= 0

def test_token_accounting(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    expected_total = (
        result.question_tokens
        + result.memory_tokens
        + result.repository_tokens
        + result.system_reserve_tokens
        + result.output_reserve_tokens
    )

    assert (
        result.estimated_total_tokens
        == expected_total
    )

def test_sources_are_independent_copies(
    builder,
    retrieval,
):

    result = builder.build(retrieval)

    assert result.sources[0] is not (
        retrieval.context.sources[0]
    )

    assert result.sources[0] == (
        retrieval.context.sources[0]
    )

def test_empty_repository_context(
    builder,
    retrieval,
):

    retrieval = replace(
        retrieval,
        context=ContextBuildResponse(),
    )

    result = builder.build(retrieval)

    assert result.has_repository_context is False

    assert result.source_count == 0

    assert result.repository_tokens == 0

def test_empty_memory(
    builder,
    retrieval,
):

    empty_memory = replace(
        retrieval.memory,
        messages=(),
        message_count=0,
        estimated_tokens=0,
    )

    retrieval = replace(
        retrieval,
        memory=empty_memory,
    )

    result = builder.build(retrieval)

    assert result.memory_messages == ()

    assert result.memory_tokens == 0

def test_repository_context_exceeds_budget(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_code_tokens=1,
        )
    )

    result = builder.build(retrieval)

    assert result.repository_context == ""

    assert result.sources == ()

    assert result.repository_tokens == 0

    assert result.repository_context_truncated is True

def test_memory_exceeds_budget(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_memory_tokens=1,
        )
    )

    result = builder.build(retrieval)

    assert result.memory_messages == ()

    assert result.memory_tokens == 0

    assert result.memory_truncated is True

def test_zero_memory_budget(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_memory_tokens=0,
        )
    )

    result = builder.build(retrieval)

    assert result.memory_messages == ()

    assert result.has_repository_context is True

def test_memory_message_limit(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_memory_messages=2,
        )
    )

    result = builder.build(retrieval)

    assert result.memory_message_count == 2

    assert result.memory_messages == (
        retrieval.memory.messages[-2:]
    )

    assert result.memory_truncated is True

def test_remove_orphan_assistant(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_memory_messages=3,
        )
    )

    result = builder.build(retrieval)

    assert result.memory_message_count == 2

    assert result.memory_messages[0].role == "user"

def test_question_exceeds_budget(
    retrieval,
):

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_total_tokens=100,
            output_reserve_tokens=50,
            system_reserve_tokens=40,
        )
    )

    with pytest.raises(
        AgentContextBudgetExceededError
    ):

        builder.build(retrieval)

def test_preserve_existing_memory_truncation(
    builder,
    retrieval,
):

    memory = replace(
        retrieval.memory,
        truncated=True,
    )

    retrieval = replace(
        retrieval,
        memory=memory,
    )

    result = builder.build(retrieval)

    assert result.memory_truncated is True

    assert result.context_truncated is True

def test_preserve_existing_repository_truncation(
    builder,
    retrieval,
):

    context = retrieval.context.model_copy(
        update={"context_truncated": True}
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    result = builder.build(retrieval)

    assert result.repository_context_truncated is True

    assert result.context_truncated is True

def test_repository_context_has_priority(
    retrieval,
):

    question_tokens = (
        AgentContextBuilder.estimate_tokens(
            retrieval.question
        ) + 4
    )

    repository_tokens = (
        AgentContextBuilder.estimate_tokens(
            retrieval.context.context
        ) + 4
    )

    builder = AgentContextBuilder(
        AgentContextConfig(
            max_total_tokens=(
                100
                + 100
                + question_tokens
                + repository_tokens
            ),
            output_reserve_tokens=100,
            system_reserve_tokens=100,
        )
    )

    result = builder.build(retrieval)

    assert result.has_repository_context is True

    assert result.memory_messages == ()

    assert result.remaining_tokens == 0

def test_invalid_retrieval_type(builder):

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(None)

def test_invalid_repository_id(
    builder,
    retrieval,
):

    retrieval = replace(
        retrieval,
        repository_id=0,
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_empty_question(
    builder,
    retrieval,
):

    retrieval = replace(
        retrieval,
        question="   ",
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_cross_conversation_memory(
    builder,
    retrieval,
):

    memory = replace(
        retrieval.memory,
        conversation_id=uuid4(),
    )

    retrieval = replace(
        retrieval,
        memory=memory,
    )

    with pytest.raises(
        InvalidAgentContextError,
        match="another conversation",
    ):

        builder.build(retrieval)

def test_missing_indexed_revision(
    builder,
    retrieval,
):

    retrieval = replace(
        retrieval,
        indexed_commit_sha="",
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_inconsistent_source_count(
    builder,
    retrieval,
):

    context = retrieval.context.model_copy(
        update={"chunks_included": 10}
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_context_without_sources(
    builder,
    retrieval,
):

    context = ContextBuildResponse(
        context="Some repository code",
        sources=[],
        chunks_included=0,
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_duplicate_source_id(
    builder,
    retrieval,
):

    original = retrieval.context.sources[0]

    duplicate = original.model_copy(
        update={"chunk_id": uuid4()}
    )

    context = retrieval.context.model_copy(
        update={
            "sources": [original, duplicate],
            "chunks_included": 2,
        }
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    with pytest.raises(
        InvalidAgentContextError,
        match="Duplicate source ID",
    ):

        builder.build(retrieval)

def test_duplicate_chunk_id(
    builder,
    retrieval,
):

    original = retrieval.context.sources[0]

    duplicate = original.model_copy(
        update={"source_id": "source_2"}
    )

    context = retrieval.context.model_copy(
        update={
            "sources": [original, duplicate],
            "chunks_included": 2,
        }
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    with pytest.raises(
        InvalidAgentContextError,
        match="Duplicate source chunk",
    ):

        builder.build(retrieval)

def test_invalid_source_line_range(
    builder,
    retrieval,
):

    source = retrieval.context.sources[0].model_copy(
        update={
            "start_line": 20,
            "end_line": 10,
        }
    )

    context = retrieval.context.model_copy(
        update={"sources": [source]}
    )

    retrieval = replace(
        retrieval,
        context=context,
    )

    with pytest.raises(
        InvalidAgentContextError
    ):

        builder.build(retrieval)

def test_strict_revision_mismatch(
    builder,
    retrieval,
):

    source = retrieval.context.sources[0].model_copy(
        update={"commit_sha": "b" * 40}
    )

    context = retrieval.context.model_copy(
        update={"sources": [source]}
    )

    retrieval = replace(
        retrieval,
        context=context,
        revision_filter_applied=True,
    )

    with pytest.raises(
        InvalidAgentContextError,
        match="Source revision",
    ):

        builder.build(retrieval)

def test_strict_revision_match(
    builder,
    retrieval,
):

    retrieval = replace(
        retrieval,
        revision_filter_applied=True,
    )

    result = builder.build(retrieval)

    assert result.revision_filter_applied is True

def test_exclude_system_and_tool_messages(
    builder,
    retrieval,
):

    memory = replace(
        retrieval.memory,
        messages=(
            LLMMessage(
                role="system",
                content="Internal instructions",
            ),
            LLMMessage(
                role="user",
                content="Explain authentication",
            ),
            LLMMessage(
                role="tool",
                content="Tool output",
            ),
        ),
        message_count=3,
    )

    retrieval = replace(
        retrieval,
        memory=memory,
    )

    result = builder.build(retrieval)

    assert result.memory_message_count == 1

    assert result.memory_messages[0].role == "user"

def test_service_factory():

    builder = get_agent_context_builder()

    assert isinstance(
        builder,
        AgentContextBuilder,
    )
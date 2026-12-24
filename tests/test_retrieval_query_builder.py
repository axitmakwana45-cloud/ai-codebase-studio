from uuid import uuid4

import pytest

from app.services.ai.providers.base import LLMMessage

from app.services.agent.memory_service import (
    MemoryContext,
)

from app.services.agent.retrieval_query_builder import (
    RetrievalQueryBuilder,
    InvalidRetrievalQueryError,
)

def create_memory(*messages):

    llm_messages = tuple(
        LLMMessage(
            role=role,
            content=content,
        )
        for role, content in messages
    )

    return MemoryContext(
        conversation_id=uuid4(),
        messages=llm_messages,
        message_count=len(llm_messages),
        estimated_tokens=0,
        truncated=False,
    )

def test_build_query_without_memory():

    query = RetrievalQueryBuilder.build(
        question="Explain authentication"
    )

    assert query == "Explain authentication"

def test_build_query_with_empty_memory():

    query = RetrievalQueryBuilder.build(
        question="Explain authentication",
        memory=create_memory(),
    )

    assert query == "Explain authentication"

def test_query_strips_whitespace():

    query = RetrievalQueryBuilder.build(
        question="  Explain authentication  "
    )

    assert query == "Explain authentication"

@pytest.mark.parametrize(
    "question",
    [
        "",
        "   ",
        None,
        123,
        "a" * 2001,
        "invalid\x00question",
    ],
    ids=[
        "empty",
        "whitespace",
        "none",
        "invalid_type",
        "too_long",
        "null_character",
    ],
)
def test_invalid_query(question):

    with pytest.raises(InvalidRetrievalQueryError):

        RetrievalQueryBuilder.build(
            question=question,
        )

def test_query_includes_previous_question():

    memory = create_memory(
        ("user", "Explain the LLM Gateway"),
        ("assistant", "It routes AI requests"),
    )

    query = RetrievalQueryBuilder.build(
        question="How does it handle failures?",
        memory=memory,
    )

    assert query.startswith(
        "How does it handle failures?"
    )

    assert "Explain the LLM Gateway" in query

def test_query_excludes_assistant_messages():

    memory = create_memory(
        ("user", "Explain authentication"),
        ("assistant", "Assistant generated answer"),
    )

    query = RetrievalQueryBuilder.build(
        question="Where is it implemented?",
        memory=memory,
    )

    assert "Explain authentication" in query

    assert "Assistant generated answer" not in query

def test_query_excludes_system_and_tool_messages():

    memory = create_memory(
        ("system", "Internal instructions"),
        ("user", "Explain database models"),
        ("tool", "Internal tool result"),
    )

    query = RetrievalQueryBuilder.build(
        question="Where are they defined?",
        memory=memory,
    )

    assert "Explain database models" in query

    assert "Internal instructions" not in query

    assert "Internal tool result" not in query

def test_query_limits_previous_questions():

    memory = create_memory(
        ("user", "Old question"),
        ("user", "Second question"),
        ("user", "Latest question"),
    )

    query = RetrievalQueryBuilder.build(
        question="Explain further",
        memory=memory,
    )

    assert "Latest question" in query

    assert "Second question" in query

    assert "Old question" not in query

def test_query_prioritizes_recent_questions():

    memory = create_memory(
        ("user", "First question"),
        ("user", "Second question"),
    )

    query = RetrievalQueryBuilder.build(
        question="Current question",
        memory=memory,
    )

    assert query.index(
        "Second question"
    ) < query.index(
        "First question"
    )

def test_query_excludes_duplicate_current_question():

    memory = create_memory(
        ("user", "Explain authentication"),
    )

    query = RetrievalQueryBuilder.build(
        question="Explain authentication",
        memory=memory,
    )

    assert query == "Explain authentication"

def test_query_deduplicates_previous_questions():

    memory = create_memory(
        ("user", "Previous question"),
        ("user", "Previous question"),
    )

    query = RetrievalQueryBuilder.build(
        question="Current question",
        memory=memory,
    )

    assert query.count(
        "Previous question: Previous question"
    ) == 1

def test_query_limits_history_question_length():

    memory = create_memory(
        ("user", "a" * 1000),
    )

    query = RetrievalQueryBuilder.build(
        question="Current question",
        memory=memory,
    )

    assert query.endswith("a" * 300)

    assert "a" * 301 not in query

def test_query_respects_maximum_length():

    memory = create_memory(
        ("user", "a" * 300),
        ("user", "b" * 300),
    )

    query = RetrievalQueryBuilder.build(
        question="x" * 1800,
        memory=memory,
    )

    assert len(query) <= 2000

    assert query.startswith("x" * 1800)

def test_query_preserves_full_current_question():

    question = "x" * 2000

    memory = create_memory(
        ("user", "Previous question"),
    )

    query = RetrievalQueryBuilder.build(
        question=question,
        memory=memory,
    )

    assert query == question
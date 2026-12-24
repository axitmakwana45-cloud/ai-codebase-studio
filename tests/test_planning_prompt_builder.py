import json

from dataclasses import replace
from uuid import uuid4

import pytest

from app.services.agent.context_builder import (
    AgentContext,
)

from app.services.agent.planning_prompt_builder import (
    PlanningPromptBuilder,
    InvalidPlanningContextError,
    PlanningPromptBudgetExceededError,
)

from app.services.ai.providers.base import (
    LLMMessage,
)


@pytest.fixture
def context():

    return AgentContext(
        conversation_id=uuid4(),

        repository_id=1,

        indexed_commit_sha="abc123",

        revision_filter_applied=True,

        question="Add refresh token support",

        retrieval_query="refresh token",

        memory_messages=(),

        repository_context="",

        sources=(),

        question_tokens=10,

        memory_tokens=0,

        repository_tokens=0,

        system_reserve_tokens=1500,

        output_reserve_tokens=2048,

        max_total_tokens=16000,

        memory_truncated=False,

        repository_context_truncated=False,
    )


@pytest.fixture
def builder():

    return PlanningPromptBuilder()


def test_build_valid_prompt(
    builder,
    context,
):

    prompt = builder.build(
        context,
        max_steps=20,
    )

    assert len(prompt.messages) == 2

    assert prompt.messages[0].role == "system"

    assert prompt.messages[-1].role == "user"

    assert prompt.max_output_tokens == 2048

    assert prompt.source_ids == ()


def test_prompt_contains_task(
    builder,
    context,
):

    prompt = builder.build(
        context,
        max_steps=20,
    )

    content = prompt.messages[-1].content

    payload = json.loads(
        content.split("\n\n", 1)[1]
    )

    assert (
        payload["current_task"]
        == context.question
    )

    assert payload["max_steps"] == 20

    assert payload["repository_id"] == 1


def test_prompt_preserves_memory(
    builder,
    context,
):

    memory = (
        LLMMessage(
            role="user",
            content="Explain authentication",
        ),
        LLMMessage(
            role="assistant",
            content="Authentication overview",
        ),
    )

    context = replace(
        context,
        memory_messages=memory,
    )

    prompt = builder.build(
        context,
        max_steps=20,
    )

    assert prompt.messages[1:3] == memory


def test_prompt_security_instructions(
    builder,
    context,
):

    prompt = builder.build(
        context,
        max_steps=20,
    )

    system = prompt.messages[0].content

    assert "untrusted" in system

    assert "Do not execute tools" in system


def test_invalid_context(builder):

    with pytest.raises(
        InvalidPlanningContextError
    ):

        builder.build(
            None,
            max_steps=20,
        )


@pytest.mark.parametrize(
    "max_steps",
    [0, -1, True, "20"],
)
def test_invalid_max_steps(
    builder,
    context,
    max_steps,
):

    with pytest.raises(
        InvalidPlanningContextError
    ):

        builder.build(
            context,
            max_steps=max_steps,
        )


def test_prompt_budget_exceeded(
    builder,
    context,
):

    context = replace(
        context,
        max_total_tokens=2050,
    )

    with pytest.raises(
        PlanningPromptBudgetExceededError
    ):

        builder.build(
            context,
            max_steps=20,
        )


def test_context_source_mismatch(
    builder,
    context,
):

    context = replace(
        context,
        repository_context="Some code",
    )

    with pytest.raises(
        InvalidPlanningContextError
    ):

        builder.build(
            context,
            max_steps=20,
        )
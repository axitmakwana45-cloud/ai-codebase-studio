import json

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import (
    AsyncMock,
    Mock,
    patch,
)
from uuid import uuid4

import pytest

from app.services.agent.context_builder import (
    AgentContext,
)

from app.services.agent.planning_prompt_builder import (
    PlanningPromptBuilder,
)

from app.services.agent.planning_service import (
    AgentPlanningService,
    InvalidAgentPlanningRequestError,
    InvalidAgentPlanResponseError,
)

from app.services.ai.providers.base import (
    LLMResponse,
)


TASK = "Add refresh token support"


def make_plan():

    return {
        "title": "Implement refresh tokens",

        "objective": "Support token renewal",

        "requirements": [
            "Inspect existing authentication",
            "Add refresh token support",
        ],

        "steps": [
            {
                "step_number": 1,
                "title": "Inspect authentication",
                "description": "Inspect relevant files.",
                "tool_name": "read_file",
                "tool_arguments": {
                    "file_path": "app/auth.py",
                },
                "source_ids": [],
            },
            {
                "step_number": 2,
                "title": "Implement refresh support",
                "description": "Add token renewal logic.",
                "tool_name": "generate_patch",
                "tool_arguments": {
                    "instruction": "Add refresh token support",
                    "target_files": ["app/auth.py"],
                },
                "source_ids": [],
            },
        ],

        "assumptions": [
            "Authentication files require inspection."
        ],

        "risks": [
            "Incorrect token expiration."
        ],
    }


@pytest.fixture
def dependencies():

    conversation_id = uuid4()

    database = Mock()

    retrieval_service = Mock()

    retrieval_service.retrieve = AsyncMock(
        return_value=SimpleNamespace(
            conversation_id=conversation_id,
            repository_id=1,
            question=TASK,
            revision_filter_applied=True,
        )
    )

    context = AgentContext(
        conversation_id=conversation_id,

        repository_id=1,

        indexed_commit_sha="abc123",

        revision_filter_applied=True,

        question=TASK,

        retrieval_query=TASK,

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

    context_builder = Mock()

    context_builder.build.return_value = context

    llm_gateway = Mock()

    llm_gateway.generate = AsyncMock(
        return_value=LLMResponse(
            content=json.dumps(make_plan()),
            provider="openai",
            model="test-model",
            input_tokens=500,
            output_tokens=200,
            finish_reason="stop",
        )
    )

    service = AgentPlanningService(
        retrieval_service=retrieval_service,
        context_builder=context_builder,
        prompt_builder=PlanningPromptBuilder(),
        llm_gateway=llm_gateway,
        max_steps=20,
    )

    with patch(
        "app.services.agent.planning_service."
        "ConversationService.get_active_conversation",
        return_value=SimpleNamespace(
            repository_id=1,
        ),
    ) as get_conversation:

        yield SimpleNamespace(
            database=database,
            conversation_id=conversation_id,
            retrieval_service=retrieval_service,
            context_builder=context_builder,
            llm_gateway=llm_gateway,
            get_conversation=get_conversation,
            service=service,
        )


async def generate(dependencies, task=TASK):

    return await dependencies.service.generate_plan(
        dependencies.database,
        user_id=1,
        conversation_id=dependencies.conversation_id,
        task=task,
    )


@pytest.mark.asyncio
async def test_generate_plan(dependencies):

    result = await generate(dependencies)

    assert result.repository_id == 1

    assert result.task == TASK

    assert result.provider == "openai"

    assert result.model == "test-model"

    assert result.indexed_commit_sha == "abc123"

    assert result.revision_filter_applied is True

    assert len(result.plan.steps) == 2

    dependencies.llm_gateway.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_task(dependencies):

    with pytest.raises(
        InvalidAgentPlanningRequestError
    ):

        await generate(
            dependencies,
            task="   ",
        )

    dependencies.get_conversation.assert_not_called()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_user_id(dependencies):

    with pytest.raises(
        InvalidAgentPlanningRequestError
    ):

        await dependencies.service.generate_plan(
            dependencies.database,
            user_id=0,
            conversation_id=(
                dependencies.conversation_id
            ),
            task=TASK,
        )


@pytest.mark.asyncio
async def test_conversation_access_failure(
    dependencies,
):

    dependencies.get_conversation.side_effect = (
        PermissionError("Access denied")
    )

    with pytest.raises(PermissionError):

        await generate(dependencies)

    dependencies.retrieval_service.retrieve.assert_not_awaited()

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_retrieval_scope_mismatch(
    dependencies,
):

    retrieval = (
        dependencies.retrieval_service
        .retrieve.return_value
    )

    retrieval.repository_id = 999

    with pytest.raises(
        InvalidAgentPlanResponseError,
        match="scope mismatch",
    ):

        await generate(dependencies)

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_revision_filter_required(
    dependencies,
):

    retrieval = (
        dependencies.retrieval_service
        .retrieve.return_value
    )

    retrieval.revision_filter_applied = False

    with pytest.raises(
        InvalidAgentPlanResponseError,
        match="strict",
    ):

        await generate(dependencies)

    dependencies.llm_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_json(dependencies):

    response = (
        dependencies.llm_gateway
        .generate.return_value
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            response,
            content="This is not JSON",
        )
    )

    with pytest.raises(
        InvalidAgentPlanResponseError
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_markdown_json_response(
    dependencies,
):

    response = (
        dependencies.llm_gateway
        .generate.return_value
    )

    content = (
        "```json\n"
        + json.dumps(make_plan())
        + "\n```"
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            response,
            content=content,
        )
    )

    result = await generate(dependencies)

    assert len(result.plan.steps) == 2


@pytest.mark.asyncio
async def test_unknown_source_reference(
    dependencies,
):

    payload = make_plan()

    payload["steps"][0]["source_ids"] = [
        "source_999"
    ]

    response = (
        dependencies.llm_gateway
        .generate.return_value
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            response,
            content=json.dumps(payload),
        )
    )

    with pytest.raises(
        InvalidAgentPlanResponseError,
        match="unknown source",
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_maximum_plan_steps(
    dependencies,
):

    dependencies.service.max_steps = 1

    with pytest.raises(
        InvalidAgentPlanResponseError,
        match="maximum allowed steps",
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_truncated_llm_response(
    dependencies,
):

    response = (
        dependencies.llm_gateway
        .generate.return_value
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            response,
            finish_reason="length",
        )
    )

    with pytest.raises(
        InvalidAgentPlanResponseError,
        match="did not complete",
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_duplicate_json_keys(
    dependencies,
):

    response = (
        dependencies.llm_gateway
        .generate.return_value
    )

    dependencies.llm_gateway.generate.return_value = (
        replace(
            response,
            content='{"title":"A","title":"B"}',
        )
    )

    with pytest.raises(
        InvalidAgentPlanResponseError
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_llm_failure_propagates(
    dependencies,
):

    dependencies.llm_gateway.generate.side_effect = (
        RuntimeError("Provider failed")
    )

    with pytest.raises(
        RuntimeError,
        match="Provider failed",
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_no_database_writes(
    dependencies,
):

    await generate(dependencies)

    dependencies.database.add.assert_not_called()

    dependencies.database.commit.assert_not_called()

    dependencies.database.delete.assert_not_called()
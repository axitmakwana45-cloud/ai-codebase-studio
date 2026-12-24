from unittest.mock import AsyncMock, Mock

import pytest

from sqlalchemy import select

from app.models.agent_step import AgentStep

from app.services.agent.agent_runner import (
    AgentExecutionRunner,
)

from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
    AgentTaskNotFoundError,
)

from app.services.agent.cancellation_service import (
    AgentTaskCancellationService,
)

from app.services.ai.providers.base import LLMResponse


@pytest.fixture
def mock_gateway():

    gateway = Mock()

    gateway.generate = AsyncMock(
        return_value=LLMResponse(
            content="Repository analysis response.",
            provider="openai",
            model="test-model",
            input_tokens=20,
            output_tokens=10,
            finish_reason="stop",
        )
    )

    return gateway


@pytest.mark.asyncio
async def test_runner_completes_task(
    db_session,
    test_agent_task,
    test_user,
    mock_gateway,
):
    runner = AgentExecutionRunner(
        llm_gateway=mock_gateway
    )

    result = await runner.run(
        db=db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.refresh(test_agent_task)

    assert result["status"] == "completed"
    assert result["executed"] is True
    assert test_agent_task.status == "completed"
    assert test_agent_task.completed_at is not None

    step = db_session.scalar(
        select(AgentStep).where(
            AgentStep.task_id == test_agent_task.id
        )
    )

    assert step is not None
    assert step.status == "completed"

    assert step.output_data["content"] == (
        "Repository analysis response."
    )

    mock_gateway.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_runner_handles_llm_failure(
    db_session,
    test_agent_task,
    test_user,
    mock_gateway,
):
    mock_gateway.generate.side_effect = RuntimeError(
        "Provider request failed."
    )

    runner = AgentExecutionRunner(
        llm_gateway=mock_gateway
    )

    with pytest.raises(RuntimeError):
        await runner.run(
            db=db_session,
            task_id=test_agent_task.id,
            user_id=test_user.id,
        )

    db_session.refresh(test_agent_task)

    assert test_agent_task.status == "failed"
    assert test_agent_task.error_message is not None
    assert test_agent_task.completed_at is not None

    step = db_session.scalar(
        select(AgentStep).where(
            AgentStep.task_id == test_agent_task.id
        )
    )

    assert step is not None
    assert step.status == "failed"
    assert step.error_message is not None


@pytest.mark.asyncio
async def test_runner_does_not_execute_cancelled_task(
    db_session,
    test_agent_task,
    test_user,
    mock_gateway,
):
    AgentTaskCancellationService.request_cancellation(
        db=db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.commit()

    runner = AgentExecutionRunner(
        llm_gateway=mock_gateway
    )

    result = await runner.run(
        db=db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result["status"] == "cancelled"
    assert result["executed"] is False

    mock_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_runner_prevents_duplicate_execution(
    db_session,
    test_agent_task,
    test_user,
    mock_gateway,
):
    AgentTaskLifecycleService.start_task(
        db=db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.commit()

    runner = AgentExecutionRunner(
        llm_gateway=mock_gateway
    )

    result = await runner.run(
        db=db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result["status"] == "running"
    assert result["executed"] is False

    mock_gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_runner_rejects_unauthorized_user(
    db_session,
    test_agent_task,
    test_user,
    mock_gateway,
):
    runner = AgentExecutionRunner(
        llm_gateway=mock_gateway
    )

    with pytest.raises(AgentTaskNotFoundError):
        await runner.run(
            db=db_session,
            task_id=test_agent_task.id,
            user_id=test_user.id + 999999,
        )

    mock_gateway.generate.assert_not_awaited()
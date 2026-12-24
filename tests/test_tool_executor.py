from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.agent.tool_executor import (
    InvalidToolExecutionContextError,
    ToolExecutionContext,
    ToolExecutor,
    ToolHandlerNotConfiguredError,
)
from app.services.agent.agent_runner import (
    get_agent_execution_runner,
)
from app.services.agent.tool_registry import (
    InvalidToolArgumentsError,
    ToolRegistry,
    UnknownToolError,
)


@pytest.fixture
def context():
    return make_context(
        "search_code",
        {"query": "authentication"},
    )


def make_context(
    tool_name,
    arguments,
    *,
    task_status="running",
    step_status="running",
):
    db = MagicMock()
    task_id = uuid4()
    step_id = uuid4()
    db.scalar.side_effect = [
        SimpleNamespace(
            id=task_id,
            user_id=4,
            repository_id=9,
            status=task_status,
        ),
        SimpleNamespace(
            id=step_id,
            task_id=task_id,
            status=step_status,
            step_type=tool_name,
            input_data={
                "tool_name": tool_name,
                "tool_arguments": arguments,
            },
        ),
    ]
    return ToolExecutionContext(
        db=db,
        user_id=4,
        repository_id=9,
        task_id=task_id,
        step_id=step_id,
        conversation_id=uuid4(),
    )


@pytest.mark.asyncio
async def test_executor_validates_and_dispatches_registered_tool(context):
    handler = MagicMock(return_value={"matches": ["app/auth.py"]})
    executor = ToolExecutor(handlers={"search_code": handler})

    result = await executor.execute_step(context=context)

    assert result.tool_name == "search_code"
    assert result.arguments == {
        "query": "authentication",
        "top_k": 8,
    }
    assert result.output == {"matches": ["app/auth.py"]}
    handler.assert_called_once_with(
        context=context,
        arguments={"query": "authentication", "top_k": 8},
    )


@pytest.mark.asyncio
async def test_executor_awaits_async_handler():
    handler = AsyncMock(return_value={"content": "source"})
    context = make_context(
        "read_file",
        {"file_path": "app/auth.py"},
    )
    executor = ToolExecutor(handlers={"read_file": handler})

    result = await executor.execute_step(context=context)

    assert result.output == {"content": "source"}
    handler.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_arguments_never_reach_handler():
    handler = MagicMock()
    context = make_context(
        "read_file",
        {"file_path": "../secrets.env"},
    )
    executor = ToolExecutor(handlers={"read_file": handler})

    with pytest.raises(InvalidToolArgumentsError):
        await executor.execute_step(context=context)

    handler.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_tool_is_rejected():
    context = make_context(
        "execute_shell",
        {"command": "whoami"},
    )
    executor = ToolExecutor()

    with pytest.raises(UnknownToolError):
        await executor.execute_step(context=context)


@pytest.mark.asyncio
async def test_registered_tool_without_handler_fails_explicitly():
    context = make_context(
        "read_file",
        {"file_path": "app/auth.py"},
    )
    executor = ToolExecutor()

    with pytest.raises(
        ToolHandlerNotConfiguredError,
        match="No handler is configured",
    ):
        await executor.execute_step(context=context)


def test_context_rejects_invalid_user():
    with pytest.raises(InvalidToolExecutionContextError):
        ToolExecutionContext(
            db=MagicMock(),
            user_id=0,
            repository_id=9,
            task_id=uuid4(),
            step_id=uuid4(),
        )


def test_default_executor_configures_every_registered_tool():
    runner = get_agent_execution_runner()

    assert set(runner.tool_executor.handlers) == {
        definition.name
        for definition in ToolRegistry().list_tools()
    }


@pytest.mark.asyncio
async def test_executor_rejects_task_outside_user_scope():
    db = MagicMock()
    db.scalar.return_value = None
    context = ToolExecutionContext(
        db=db,
        user_id=4,
        repository_id=9,
        task_id=uuid4(),
        step_id=uuid4(),
    )
    handler = MagicMock()

    with pytest.raises(InvalidToolExecutionContextError):
        await ToolExecutor(
            handlers={"read_file": handler}
        ).execute_step(context=context)

    handler.assert_not_called()

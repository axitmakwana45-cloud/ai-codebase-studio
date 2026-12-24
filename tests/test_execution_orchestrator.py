
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.schemas.agent_execution import (
    TestExecutionResult as ExecutionResult,
    FailureAnalysis,
)

from app.services.agent.execution_orchestrator import (
    ExecutionOrchestrator,
)

@pytest.fixture
def dependencies():

    task_id = uuid4()
    execution_id = uuid4()

    context = SimpleNamespace(
        task_id=task_id,
        user_id=1,
    )

    workspace = MagicMock()

    state = {
        "workspace_closed": False
    }

    @asynccontextmanager
    async def create_workspace(*args, **kwargs):

        try:
            yield workspace

        finally:
            state["workspace_closed"] = True

    execution_service = MagicMock()

    execution_service.prepare.return_value = context

    workspace_service = MagicMock()

    workspace_service.create.side_effect = (
        create_workspace
    )

    patch_service = MagicMock()

    test_runner = MagicMock()

    test_runner.run = AsyncMock(
        return_value=ExecutionResult(
            status="passed",
            exit_code=0,
            stdout="8 passed",
            duration_seconds=1,
        )
    )

    analysis_service = MagicMock()

    analysis_service.analyze = AsyncMock()

    analysis_service._redact.side_effect = (
        lambda value: value
    )

    persistence = MagicMock()

    persistence.create_execution.return_value = (
        SimpleNamespace(id=execution_id)
    )

    persistence.complete_execution.side_effect = (
        lambda db, **kwargs: kwargs["result"]
    )

    orchestrator = ExecutionOrchestrator(
        execution_service=execution_service,
        workspace_service=workspace_service,
        patch_application_service=patch_service,
        test_runner_service=test_runner,
        failure_analysis_service=analysis_service,
        persistence_service=persistence,
    )

    return SimpleNamespace(
        orchestrator=orchestrator,
        task_id=task_id,
        execution_id=execution_id,
        context=context,
        workspace=workspace,
        state=state,
        execution_service=execution_service,
        workspace_service=workspace_service,
        patch_service=patch_service,
        test_runner=test_runner,
        analysis_service=analysis_service,
        persistence=persistence,
        db=MagicMock(),
    )

async def execute(dependencies):

    return await dependencies.orchestrator.execute(
        dependencies.db,
        user_id=1,
        task_id=dependencies.task_id,
        request=MagicMock(),
        github_client=MagicMock(),
    )

@pytest.mark.asyncio
async def test_successful_execution(dependencies):

    result = await execute(dependencies)

    assert result.status == "passed"

    dependencies.patch_service.apply.assert_called_once()

    dependencies.test_runner.run.assert_awaited_once()

    dependencies.analysis_service.analyze.assert_not_called()

    assert dependencies.state[
        "workspace_closed"
    ] is True

    assert dependencies.db.commit.call_count == 2

@pytest.mark.asyncio
async def test_patch_application_failure(
    dependencies,
):

    dependencies.patch_service.apply.side_effect = (
        RuntimeError("Patch conflict")
    )

    result = await execute(dependencies)

    assert result.status == "error"

    dependencies.test_runner.run.assert_not_called()

    assert dependencies.state[
        "workspace_closed"
    ] is True

@pytest.mark.asyncio
async def test_runner_failure(dependencies):

    dependencies.test_runner.run.side_effect = (
        RuntimeError("Docker unavailable")
    )

    result = await execute(dependencies)

    assert result.status == "error"

    dependencies.persistence.complete_execution \
        .assert_called_once()

    assert dependencies.state[
        "workspace_closed"
    ] is True

@pytest.mark.asyncio
async def test_validation_failure(dependencies):

    dependencies.execution_service.prepare.side_effect = (
        ValueError("Invalid execution context")
    )

    with pytest.raises(ValueError):

        await execute(dependencies)

    dependencies.persistence.create_execution \
        .assert_not_called()

    dependencies.workspace_service.create \
        .assert_not_called()

@pytest.mark.asyncio
async def test_failed_tests_trigger_analysis(
    dependencies,
):

    failed = ExecutionResult(
        status="failed",
        exit_code=1,
        duration_seconds=1,
    )

    dependencies.test_runner.run.return_value = failed

    dependencies.analysis_service.analyze.return_value = (
        FailureAnalysis(
            summary="Test failed",
            root_cause="Assertion failed",
            suggested_fix="Review implementation",
        )
    )

    dependencies.persistence.get_execution.return_value = (
        failed
    )

    await execute(dependencies)

    dependencies.analysis_service.analyze \
        .assert_awaited_once()

    saved_result = (
        dependencies.persistence
        .complete_execution.call_args.kwargs["result"]
    )

    assert saved_result.status == "failed"

    assert dependencies.state[
        "workspace_closed"
    ] is True

@pytest.mark.asyncio
async def test_analysis_failure_preserves_test_result(
    dependencies,
):

    failed = ExecutionResult(
        status="failed",
        exit_code=1,
        duration_seconds=1,
    )

    dependencies.test_runner.run.return_value = failed

    dependencies.analysis_service.analyze.side_effect = (
        RuntimeError("Provider unavailable")
    )

    dependencies.persistence.get_execution.return_value = (
        failed
    )

    result = await execute(dependencies)

    assert result.status == "failed"

    dependencies.persistence.complete_execution \
        .assert_called_once()

    assert dependencies.db.commit.call_count >= 2
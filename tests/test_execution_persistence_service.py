
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.models.agent_execution import AgentExecution

from app.schemas.agent_execution import (
    TestExecutionResult as ExecutionResult,
)
from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)
from app.services.agent.execution_persistence_service import (
    ExecutionPersistenceService,
    StoredExecutionNotFoundError,
    InvalidStoredExecutionStateError,
)

@pytest.fixture
def service():

    return ExecutionPersistenceService()

@pytest.fixture
def execution():

    return AgentExecution(
        id=uuid4(),
        task_id=uuid4(),
        patch_ids=[str(uuid4())],
        base_commit_sha="a" * 40,
        status="running",
        stdout="",
        stderr="",
        duration_seconds=0,
        output_truncated=False,
        created_at=datetime.now(timezone.utc),
    )

def test_get_execution(
    service,
    execution,
):

    db = MagicMock()

    db.scalar.return_value = execution

    result = service.get_execution(
        db,
        user_id=1,
        execution_id=execution.id,
    )

    assert result.id == execution.id
    assert result.status == "running"

def test_execution_not_found(service):

    db = MagicMock()

    db.scalar.return_value = None

    with pytest.raises(
        StoredExecutionNotFoundError
    ):

        service.get_execution(
            db,
            user_id=2,
            execution_id=uuid4(),
        )

def test_complete_execution(
    service,
    execution,
):

    db = MagicMock()

    db.scalar.return_value = execution

    result = service.complete_execution(
        db,
        user_id=1,
        execution_id=execution.id,
        result=ExecutionResult(
            status="passed",
            exit_code=0,
            stdout="8 passed",
            duration_seconds=2.5,
        ),
    )

    assert result.status == "passed"
    assert result.exit_code == 0
    assert result.stdout == "8 passed"
    assert result.completed_at is not None

    db.flush.assert_called_once()
    db.commit.assert_not_called()

def test_completed_execution_cannot_complete_again(
    service,
    execution,
):

    db = MagicMock()

    execution.status = "passed"

    db.scalar.return_value = execution

    with pytest.raises(
        InvalidStoredExecutionStateError
    ):

        service.complete_execution(
            db,
            user_id=1,
            execution_id=execution.id,
            result=ExecutionResult(
                status="failed",
                exit_code=1,
                duration_seconds=1,
            ),
        )


def test_create_execution(service):

    db = MagicMock()

    task_id = uuid4()
    patch_id = uuid4()
    step_id = uuid4()

    db.scalar.return_value = SimpleNamespace(
        id=task_id,
        repository_id=1,
        status="queued",
    )

    patch = SimpleNamespace(
        id=patch_id,
        task_id=task_id,
        step_id=step_id,
        file_path="app/example.py",
        operation="create",
        base_commit_sha="a" * 40,
        original_content=None,
        proposed_content="print('Hello')\n",
        original_content_hash=None,
        original_blob_sha=None,
        diff=(
            "--- /dev/null\n"
            "+++ b/app/example.py\n"
            "@@ -0,0 +1 @@\n"
            "+print('Hello')\n"
        ),
    )

    context = SimpleNamespace(
        task_id=task_id,
        user_id=1,
        repository_id=1,
        base_commit_sha="a" * 40,
        patches=[patch],
    )

    result = service.create_execution(
        db,
        user_id=1,
        context=context,
    )

    assert result.task_id == task_id
    assert result.patch_ids == [str(patch_id)]
    assert result.base_commit_sha == "a" * 40
    assert result.status == "running"

    # Verify patch fingerprint.
    assert result.patch_hash is not None
    assert len(result.patch_hash) == 64

    assert result.patch_hash == calculate_patch_fingerprint(
        context.patches
    )

    db.add.assert_called_once_with(result)
    db.flush.assert_called_once()
    db.refresh.assert_called_once_with(result)

def test_create_cross_user_execution(service):

    db = MagicMock()

    context = SimpleNamespace(
        user_id=1
    )

    with pytest.raises(
        StoredExecutionNotFoundError
    ):

        service.create_execution(
            db,
            user_id=2,
            context=context,
        )

    db.add.assert_not_called()

def test_list_empty_executions(service):

    db = MagicMock()

    task_id = uuid4()

    db.scalar.side_effect = [
        SimpleNamespace(id=task_id),
        0,
    ]

    db.scalars.return_value.all.return_value = []

    result = service.list_executions(
        db,
        user_id=1,
        task_id=task_id,
    )

    assert result.total == 0
    assert result.executions == []

def test_list_invalid_pagination(service):

    db = MagicMock()

    db.scalar.return_value = SimpleNamespace(
        id=uuid4()
    )

    with pytest.raises(ValueError):

        service.list_executions(
            db,
            user_id=1,
            task_id=uuid4(),
            limit=101,
        )
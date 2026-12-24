
from uuid import uuid4

import pytest

from pydantic import ValidationError

from app.schemas.agent_execution import (
    AgentExecutionRequest,
)

from app.services.agent.execution_service import (
    ExecutionService,
    ExecutionNotFoundError,
)

from unittest.mock import MagicMock


def test_valid_execution_request():

    patch_id = uuid4()

    request = AgentExecutionRequest(
        patch_ids=[patch_id],
    )

    assert request.patch_ids == [patch_id]


def test_empty_patch_ids():

    with pytest.raises(ValidationError):

        AgentExecutionRequest(
            patch_ids=[],
        )


def test_duplicate_patch_ids():

    patch_id = uuid4()

    with pytest.raises(ValidationError):

        AgentExecutionRequest(
            patch_ids=[patch_id, patch_id],
        )


def test_patch_limit_exceeded():

    with pytest.raises(ValidationError):

        AgentExecutionRequest(
            patch_ids=[
                uuid4() for _ in range(6)
            ],
        )


def test_arbitrary_command_rejected():

    with pytest.raises(ValidationError):

        AgentExecutionRequest(
            patch_ids=[uuid4()],
            command="python main.py",
        )


def test_missing_or_unauthorized_task():

    db = MagicMock()
    db.scalar.return_value = None

    service = ExecutionService()

    with pytest.raises(ExecutionNotFoundError):

        service.prepare(
            db,
            user_id=1,
            task_id=uuid4(),
            request=AgentExecutionRequest(
                patch_ids=[uuid4()],
            ),
        )

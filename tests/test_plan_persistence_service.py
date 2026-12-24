from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep

from app.schemas.agent_plan import (
    AgentPlanResponse,
)

from app.services.agent.plan_persistence_service import (
    PlanPersistenceService,
    InvalidStoredPlanError,
    StoredPlanNotFoundError,
)

@pytest.fixture
def plan_result():

    return AgentPlanResponse.model_validate({
        "conversation_id": uuid4(),

        "repository_id": 1,

        "task": "Fix authentication bug",

        "plan": {
            "title": "Fix authentication",

            "objective": "Improve authentication",

            "requirements": [
                "Fix authentication bug",
            ],

            "steps": [
                {
                    "step_number": 1,

                    "title": "Search authentication",

                    "description": (
                        "Inspect authentication code."
                    ),

                    "tool_name": "search_code",

                    "tool_arguments": {
                        "query": "authentication",
                    },

                    "source_ids": [],
                },
                {
                    "step_number": 2,

                    "title": "Prepare patch",

                    "description": (
                        "Generate proposed fix."
                    ),

                    "tool_name": "generate_patch",

                    "tool_arguments": {
                        "instruction": (
                            "Fix authentication bug"
                        ),
                        "target_files": ["app/auth.py"],
                    },

                    "source_ids": [],
                },
            ],

            "assumptions": [],

            "risks": [],
        },

        "provider": "openai",

        "model": "test-model",

        "indexed_commit_sha": "abc123",

        "revision_filter_applied": True,

        "available_sources": [],

        "estimated_input_tokens": 500,

        "has_repository_context": False,

        "context_truncated": False,
    })

@pytest.fixture
def service():

    return PlanPersistenceService(
        max_steps=20,
    )

@pytest.fixture
def mock_db():

    db = MagicMock()

    def add_record(record):

        now = datetime.now(timezone.utc)

        record.id = uuid4()

        record.created_at = now

        if isinstance(record, AgentTask):

            record.updated_at = now

    db.add.side_effect = add_record

    return db

@pytest.fixture
def owned_conversation():

    with patch(
        "app.services.agent.plan_persistence_service."
        "ConversationService.get_active_conversation",

        return_value=SimpleNamespace(
            repository_id=1,
        ),
    ) as mocked:

        yield mocked

def test_save_plan(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    response = service.save_plan(
        mock_db,
        user_id=1,
        result=plan_result,
    )

    assert response.status == "queued"

    assert len(response.steps) == 2

    assert response.repository_id == 1

    assert response.plan.indexed_commit_sha == "abc123"

    assert mock_db.add.call_count == 3

    mock_db.commit.assert_not_called()

def test_steps_are_pending(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    response = service.save_plan(
        mock_db,
        user_id=1,
        result=plan_result,
    )

    assert all(
        step.status == "pending"
        for step in response.steps
    )

    assert all(
        step.started_at is None
        for step in response.steps
    )

def test_normalized_arguments_are_saved(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    response = service.save_plan(
        mock_db,
        user_id=1,
        result=plan_result,
    )

    assert (
        response.steps[0]
        .tool_arguments["top_k"]
        == 8
    )

def test_task_and_steps_are_linked(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    response = service.save_plan(
        mock_db,
        user_id=1,
        result=plan_result,
    )

    records = [
        call.args[0]
        for call in mock_db.add.call_args_list
    ]

    task = records[0]

    steps = records[1:]

    assert isinstance(task, AgentTask)

    assert task.id == response.task_id

    assert all(
        isinstance(step, AgentStep)
        for step in steps
    )

    assert all(
        step.task_id == task.id
        for step in steps
    )

def test_repository_scope_mismatch(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    owned_conversation.return_value.repository_id = 99

    with pytest.raises(
        InvalidStoredPlanError,
        match="scope mismatch",
    ):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.add.assert_not_called()

def test_conversation_access_denied(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    owned_conversation.side_effect = (
        PermissionError("Access denied")
    )

    with pytest.raises(PermissionError):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.add.assert_not_called()

def test_strict_revision_required(
    service,
    mock_db,
    plan_result,
):

    plan_result.revision_filter_applied = False

    with pytest.raises(
        InvalidStoredPlanError,
    ):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.add.assert_not_called()

def test_invalid_tool_rejected(
    service,
    mock_db,
    plan_result,
):

    plan_result.plan.steps[0].tool_name = (
        "execute_shell"
    )

    with pytest.raises(
        InvalidStoredPlanError,
    ):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.add.assert_not_called()

def test_step_limit(
    mock_db,
    plan_result,
):

    service = PlanPersistenceService(
        max_steps=1,
    )

    with pytest.raises(
        InvalidStoredPlanError,
    ):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.add.assert_not_called()

def test_plan_not_found(
    service,
    mock_db,
):

    mock_db.scalar.return_value = None

    with pytest.raises(
        StoredPlanNotFoundError,
    ):

        service.get_plan(
            mock_db,
            user_id=1,
            task_id=uuid4(),
        )

def test_existing_non_planning_task_rejected(
    service,
    mock_db,
):

    mock_db.scalar.return_value = SimpleNamespace(
        plan_data=None,
    )

    with pytest.raises(
        StoredPlanNotFoundError,
    ):

        service.get_plan(
            mock_db,
            user_id=1,
            task_id=uuid4(),
        )

def test_persistence_failure_propagates(
    service,
    mock_db,
    plan_result,
    owned_conversation,
):

    mock_db.flush.side_effect = [
        None,
        RuntimeError("Database failure"),
    ]

    with pytest.raises(
        RuntimeError,
        match="Database failure",
    ):

        service.save_plan(
            mock_db,
            user_id=1,
            result=plan_result,
        )

    mock_db.begin_nested.assert_called_once()

    mock_db.commit.assert_not_called()
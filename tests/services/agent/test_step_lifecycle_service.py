import pytest

from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
)
from app.services.agent.step_lifecycle_service import (
    AgentStepLifecycleService,
    InvalidAgentStepTransitionError,
)


@pytest.fixture
def running_task(db_session, test_agent_task, test_user):
    return AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )


@pytest.fixture
def agent_step(db_session, running_task, test_user):
    return AgentStepLifecycleService.create_step(
        db_session,
        task_id=running_task.id,
        user_id=test_user.id,
        step_type="analysis",
    )


def test_create_step(agent_step):
    assert agent_step.status == "pending"
    assert agent_step.step_number == 1
    assert agent_step.step_type == "analysis"


def test_start_step(
    db_session, running_task, agent_step, test_user
):
    result = AgentStepLifecycleService.start_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
    )

    assert result.status == "running"
    assert result.started_at is not None


def test_complete_step(
    db_session, running_task, agent_step, test_user
):
    AgentStepLifecycleService.start_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
    )

    result = AgentStepLifecycleService.complete_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
        output_data={"result": "Analysis completed"},
    )

    assert result.status == "completed"
    assert result.completed_at is not None
    assert result.output_data == {
        "result": "Analysis completed"
    }


def test_fail_step(
    db_session, running_task, agent_step, test_user
):
    AgentStepLifecycleService.start_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
    )

    result = AgentStepLifecycleService.fail_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
        error_message="Analysis failed",
    )

    assert result.status == "failed"
    assert result.error_message == "Analysis failed"
    assert result.completed_at is not None


def test_skip_step(
    db_session, running_task, agent_step, test_user
):
    result = AgentStepLifecycleService.skip_step(
        db_session,
        task_id=running_task.id,
        step_id=agent_step.id,
        user_id=test_user.id,
    )

    assert result.status == "skipped"
    assert result.completed_at is not None


def test_cannot_complete_pending_step(
    db_session, running_task, agent_step, test_user
):
    with pytest.raises(InvalidAgentStepTransitionError):
        AgentStepLifecycleService.complete_step(
            db_session,
            task_id=running_task.id,
            step_id=agent_step.id,
            user_id=test_user.id,
            output_data={},
        )


def test_step_number_increments(
    db_session, running_task, agent_step, test_user
):
    second_step = AgentStepLifecycleService.create_step(
        db_session,
        task_id=running_task.id,
        user_id=test_user.id,
        step_type="planning",
    )

    assert agent_step.step_number == 1
    assert second_step.step_number == 2
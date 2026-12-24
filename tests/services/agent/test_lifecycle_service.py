
import pytest

from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
    AgentTaskNotFoundError,
    InvalidAgentTaskTransitionError,
)


def test_start_task(db_session, test_agent_task, test_user):
    result = AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result.status == "running"
    assert result.started_at is not None


def test_complete_task(db_session, test_agent_task, test_user):
    AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    result = AgentTaskLifecycleService.complete_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result.status == "completed"
    assert result.completed_at is not None


def test_fail_task(db_session, test_agent_task, test_user):
    result = AgentTaskLifecycleService.fail_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
        error_message="Test execution failed",
    )

    assert result is True
    db_session.refresh(test_agent_task)
    assert test_agent_task.status == "failed"
    assert test_agent_task.error_message == "Test execution failed"
    assert test_agent_task.completed_at is not None


def test_cancel_task(db_session, test_agent_task, test_user):
    result = AgentTaskLifecycleService.cancel_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result is True
    db_session.refresh(test_agent_task)
    assert test_agent_task.status == "cancelled"


def test_cannot_complete_queued_task(
    db_session,
    test_agent_task,
    test_user,
):
    with pytest.raises(InvalidAgentTaskTransitionError):
        AgentTaskLifecycleService.complete_task(
            db_session,
            task_id=test_agent_task.id,
            user_id=test_user.id,
        )


def test_user_cannot_access_another_users_task(
    db_session,
    test_agent_task,
):
    with pytest.raises(AgentTaskNotFoundError):
        AgentTaskLifecycleService.start_task(
            db_session,
            task_id=test_agent_task.id,
            user_id=999999,
        )


def test_fail_task_truncates_long_error_message(
    db_session,
    test_agent_task,
    test_user,
):
    AgentTaskLifecycleService.fail_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
        error_message="x" * 5000,
    )

    db_session.refresh(test_agent_task)
    assert len(test_agent_task.error_message) == 4000


def test_is_cancelled_reads_persisted_status(
    db_session,
    test_agent_task,
    test_user,
):
    AgentTaskLifecycleService.cancel_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert AgentTaskLifecycleService.is_cancelled(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

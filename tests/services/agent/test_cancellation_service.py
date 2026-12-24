import pytest

from app.models.agent_step import AgentStep

from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
)

from app.services.agent.cancellation_service import (
    AgentTaskCancellationService,
    AgentTaskCancelledError,
)


def test_cancel_queued_task(
    db_session, test_agent_task, test_user
):
    result = AgentTaskCancellationService.request_cancellation(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.refresh(test_agent_task)

    assert result is True
    assert test_agent_task.status == "cancelled"
    assert test_agent_task.completed_at is not None


def test_cancel_running_task(
    db_session, test_agent_task, test_user
):
    AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    result = AgentTaskCancellationService.request_cancellation(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.refresh(test_agent_task)

    assert result is True
    assert test_agent_task.status == "cancelled"


def test_cancellation_skips_unfinished_steps(
    db_session, test_agent_task, test_user
):
    AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    pending_step = AgentStep(
        task_id=test_agent_task.id,
        step_number=1,
        step_type="analysis",
        status="pending",
    )

    running_step = AgentStep(
        task_id=test_agent_task.id,
        step_number=2,
        step_type="planning",
        status="running",
    )

    completed_step = AgentStep(
        task_id=test_agent_task.id,
        step_number=3,
        step_type="analysis",
        status="completed",
    )

    db_session.add_all([
        pending_step,
        running_step,
        completed_step,
    ])

    db_session.flush()

    AgentTaskCancellationService.request_cancellation(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    db_session.refresh(pending_step)
    db_session.refresh(running_step)
    db_session.refresh(completed_step)

    assert pending_step.status == "skipped"
    assert running_step.status == "skipped"
    assert completed_step.status == "completed"


def test_raise_if_cancelled(
    db_session, test_agent_task, test_user
):
    AgentTaskCancellationService.request_cancellation(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    with pytest.raises(AgentTaskCancelledError):
        AgentTaskCancellationService.raise_if_cancelled(
            db_session,
            task_id=test_agent_task.id,
            user_id=test_user.id,
        )


def test_cannot_cancel_completed_task(
    db_session, test_agent_task, test_user
):
    AgentTaskLifecycleService.start_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    AgentTaskLifecycleService.complete_task(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    result = AgentTaskCancellationService.request_cancellation(
        db_session,
        task_id=test_agent_task.id,
        user_id=test_user.id,
    )

    assert result is False
    assert test_agent_task.status == "completed"
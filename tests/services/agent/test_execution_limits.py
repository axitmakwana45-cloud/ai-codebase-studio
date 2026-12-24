from datetime import datetime, timedelta, timezone

import pytest

from app.core.settings import get_settings
from app.models.agent_step import AgentStep

from app.services.agent.execution_limits import (
    AgentExecutionLimits,
    AgentTaskTimeoutError,
    AgentStepLimitExceededError,
)


def test_task_within_timeout(test_agent_task):
    now = datetime.now(timezone.utc)

    test_agent_task.started_at = now

    AgentExecutionLimits.ensure_task_not_timed_out(
        test_agent_task,
        now=now,
    )


def test_task_timeout_exceeded(test_agent_task):
    settings = get_settings()
    now = datetime.now(timezone.utc)

    test_agent_task.started_at = now - timedelta(
        seconds=settings.AGENT_TASK_TIMEOUT_SECONDS + 1
    )

    with pytest.raises(AgentTaskTimeoutError):
        AgentExecutionLimits.ensure_task_not_timed_out(
            test_agent_task,
            now=now,
        )


def test_step_limit_not_exceeded(
    db_session, test_agent_task
):
    AgentExecutionLimits.ensure_step_limit_not_exceeded(
        db_session,
        task_id=test_agent_task.id,
    )


def test_step_limit_exceeded(
    db_session, test_agent_task
):
    settings = get_settings()

    for step_number in range(
        1, settings.AGENT_MAX_STEPS + 1
    ):
        step = AgentStep(
            task_id=test_agent_task.id,
            step_number=step_number,
            step_type="analysis",
            status="completed",
        )

        db_session.add(step)

    db_session.flush()

    with pytest.raises(AgentStepLimitExceededError):
        AgentExecutionLimits.ensure_step_limit_not_exceeded(
            db_session,
            task_id=test_agent_task.id,
        )
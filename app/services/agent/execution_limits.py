from datetime import datetime,timezone

from sqlalchemy import func,select
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models.agent_step import AgentStep
from app.models.agent_task import AgentTask


class AgentTaskTimeoutError(Exception):
    """
    Raised when an agent task exceeds its alowed execution time
    """


class AgentStepLimitExceededError(Exception):
    """
    Raised when an agent task exceeds its maximum allowed steps.
    """

class AgentExecutionLimits:

    @staticmethod
    def ensure_task_not_timed_out(
        task : AgentTask,
        now : datetime | None = None
    ) -> None:

        if task.started_at is None:
            return

        settings = get_settings()
        now = now or datetime.now(timezone.utc)

        started_at = task.started_at

        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)

        elapsed__second = (now - started_at).total_seconds()

        if elapsed__second >= settings.AGENT_TASK_TIMEOUT_SECONDS:
            raise AgentTaskTimeoutError(
                "agent task exceeded its execution timeout"
                f"of {settings.AGENT_TASK_TIMEOUT_SECONDS} seconds."
            )


    @staticmethod
    def ensure_step_limit_not_exceeded(
        db : Session,
        task_id,
    ) -> None:

        settings = get_settings()

        current_steps = db.scalar(
            select(func.count())
            .select_from(AgentStep)
            .where(AgentStep.task_id == task_id)
        ) or 0

        if current_steps >= settings.AGENT_MAX_STEPS:
            raise AgentStepLimitExceededError(
                "Agent task reached its maximum step limit "
                f"of {settings.AGENT_MAX_STEPS}."
            )

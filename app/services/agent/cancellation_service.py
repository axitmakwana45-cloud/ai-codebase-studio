
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep
from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
    AgentTaskNotFoundError,
)


class AgentTaskCancelledError(Exception):
    """Raised when an agent worker detects a cancellation request."""


class AgentTaskCancellationService:

    @staticmethod
    def request_cancellation(
        db: Session,
        task_id: UUID,
        user_id: int,
    ) -> bool:
        """
        Mark a queued/running task as cancelled.

        Returns False when the task is already in a terminal state.
        The caller owns the transaction and must commit.
        """

        cancelled = AgentTaskLifecycleService.cancel_task(
            db=db,
            task_id=task_id,
            user_id=user_id,
        )

        if not cancelled:
            return False

        now = datetime.now(timezone.utc)

        # Any unfinished step must not remain pending/running
        # after its parent task has been cancelled.
        db.execute(
            update(AgentStep)
            .where(
                AgentStep.task_id == task_id,
                AgentStep.status.in_(["pending", "running"]),
            )
            .values(
                status="skipped",
                error_message="Skipped because the agent task was cancelled.",
                completed_at=now,
            )
            .execution_options(synchronize_session="fetch")
        )

        db.flush()
        return True

    @staticmethod
    def is_cancellation_requested(
        db: Session,
        task_id: UUID,
        user_id: int,
    ) -> bool:
        status = db.scalar(
            select(AgentTask.status).where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
        )

        if status is None:
            raise AgentTaskNotFoundError(
                "Agent task not found."
            )

        return status == "cancelled"

    @classmethod
    def raise_if_cancelled(
        cls,
        db: Session,
        task_id: UUID,
        user_id: int,
    ) -> None:
        if cls.is_cancellation_requested(
            db=db,
            task_id=task_id,
            user_id=user_id,
        ):
            raise AgentTaskCancelledError(
                "Agent task cancellation was requested."
            )

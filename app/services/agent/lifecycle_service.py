from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select,update
from sqlalchemy.orm import Session
from app.models.agent_task import AgentTask

class AgentTaskNotFoundError(Exception):
    """Agent task does not exist or is not accessible."""


class InvalidAgentTaskTransitionError(Exception):
    """Requested task state transition is not allowed."""


class AgentTaskLifecycleService:

    """
    Manages agent task lifecycle and state transitions.

    Responsibilities:
    - Start queued tasks.
    - Complete running tasks.
    - Fail tasks safely.
    - Cancel queued or running tasks.
    - Check cancellation status.

    This service never commits or rolls back transactions.
    """

    ACTIVE_STATUSES = ("queued",'running')

    @staticmethod
    def _get_task(
        db : Session,
        *,
        task_id : UUID,
        user_id : int,
    ) -> AgentTask:

        task = db.scalar(
            select(AgentTask).where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
        )

        if task is None:
            raise AgentTaskNotFoundError(
                "Agent task not found"
            )

        return task

    @classmethod
    def start_task(
        cls,
        db : Session,
        *,
        task_id : UUID,
        user_id : int,
    ) -> AgentTask:
        """
        Transition queued -> running.

        Atomic update prevents multiple workers from
        starting the same task simultaneously.
        """

        now  = datetime.now(timezone.utc)

        result = db.execute(
            update(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
                AgentTask.status == "queued",
            )
            .values(
                status="running",
                started_at=now,
                error_message=None,
                updated_at=now,
            )
        )

        if result.rowcount != 1:
            task = cls._get_task(
                db,
                task_id=task_id,
                user_id=user_id
            )

            raise InvalidAgentTaskTransitionError(
                f"cannot start task with status '{task.status}."
            )

        db.flush()

        return cls._get_task(
            db,
            task_id = task_id,
            user_id = user_id,
        )

    @classmethod
    def complete_task(
        cls,
        db : Session,
        *,
        task_id : UUID,
        user_id : int,
    )-> AgentTask:
        """
        Transition running -> completed.
        A cancelled task cannot become completed.
        """

        now = datetime.now(timezone.utc)

        result = db.execute(
            update(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
                AgentTask.status == "running",
            )
            .values(
                status="completed",
                completed_at=now,
                updated_at=now,
                error_message=None,
            )
        )

        if result.rowcount != 1:
            task = cls._get_task(
                db,
                task_id=task_id,
                user_id=user_id,
            )

            raise InvalidAgentTaskTransitionError(
                f"Cannot complete task with status '{task.status}'."
            )

        db.flush()

        return cls._get_task(
            db,
            task_id=task_id,
            user_id=user_id,
        )

    @classmethod
    def fail_task(
        cls,
        db: Session,
        *,
        task_id: UUID,
        user_id: int,
        error_message: str,
    ) -> bool:
        """
        Transition queued/running -> failed.

        Returns False if the task was already cancelled
        or reached another terminal state.
        """

        now = datetime.now(timezone.utc)

        result = db.execute(
            update(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
                AgentTask.status.in_(cls.ACTIVE_STATUSES),
            )
            .values(
                status="failed",
                error_message=error_message[:4000],
                completed_at=now,
                updated_at=now,
            )
        )

        db.flush()

        return result.rowcount == 1

    @classmethod
    def cancel_task(
        cls,
        db: Session,
        *,
        task_id: UUID,
        user_id: int,
    ) -> bool:
        """
        Transition queued/running -> cancelled.

        Returns True if cancellation was accepted.
        Returns False if the task is already terminal.
        """

        now = datetime.now(timezone.utc)

        result = db.execute(
            update(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
                AgentTask.status.in_(cls.ACTIVE_STATUSES),
            )
            .values(
                status="cancelled",
                completed_at=now,
                updated_at=now,
            )
        )

        if result.rowcount == 0:
            # Distinguish a missing task from an already
            # completed, failed, or cancelled task.
            cls._get_task(
                db,
                task_id=task_id,
                user_id=user_id,
            )

        db.flush()

        return result.rowcount == 1

    @classmethod
    def is_cancelled(
        cls,
        db: Session,
        *,
        task_id: UUID,
        user_id: int,
    ) -> bool:
        """
        Check whether a task has been cancelled.

        The worker should call this between execution steps.
        """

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
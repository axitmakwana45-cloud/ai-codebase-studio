
from datetime import datetime, timezone
from uuid import UUID
from typing import Any

from sqlalchemy import select,func
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep
from app.services.agent.execution_limits import (
    AgentExecutionLimits,
)


class AgentStepNotFoundError(Exception):
    pass


class InvalidAgentStepTransitionError(Exception):
    pass

class AgentStepLifecycleService:

    @staticmethod
    def _get_running_task(
        db : Session,
        task_id : UUID,
        user_id : int,
    )-> AgentTask:


        task = db.scalar(
            select(AgentTask).where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
            .with_for_update()
        )


        if task is None:
            raise AgentStepNotFoundError("agent step not found")

        if task.status != "running":
            raise InvalidAgentStepTransitionError(
                f"cannot manage steps while task is {task.status}"
            )

        AgentExecutionLimits.ensure_task_not_timed_out(task)

        return task

    @staticmethod
    def _get_step(
        db : Session,
        task_id : UUID,
        step_id : UUID,
        user_id : int,
    ) -> AgentStep:

        step = db.scalar(
            select(AgentStep)
            .join(
                AgentTask,
                AgentTask.id == AgentStep.task_id,
            )
        .where(
            AgentStep.id == step_id,
            AgentStep.task_id == task_id,
            AgentTask.user_id == user_id,
        ).with_for_update()
        )

        if step is None:
            raise AgentStepNotFoundError(
                "agent step not found"
            )
        return step

    @classmethod
    def create_step(
        cls,
        db : Session,
        task_id : UUID,
        user_id : int,
        step_type : str,
        input_data : dict[str,Any] | None = None,
    ) -> AgentStep:

        if not step_type or len(step_type) > 50:
            raise ValueError(
                "step_type must contain between 1 and 50 characters"
            )

        task = cls._get_running_task(
            db = db,
            task_id=task_id,
            user_id=user_id,
        )

        AgentExecutionLimits.ensure_step_limit_not_exceeded(
            db = db,
            task_id=task_id,
        )

        next_step_number = (
            db.scalar(
                select(func.coalesce(func.max(AgentStep.step_number), 0))
                .where(AgentStep.task_id == task_id)
            )
            or 0
        ) + 1


        step = AgentStep(
            task_id=task_id,
            step_number=next_step_number,
            step_type=step_type,
            status="pending",
            input_data=input_data,
        )

        db.add(step)
        db.flush()

        return step

    @classmethod
    def start_step(
        cls,
        db: Session,
        task_id : UUID,
        step_id : UUID,
        user_id : int,
    ) -> AgentStep:

        cls._get_running_task(db,task_id,user_id)

        step = cls._get_step(
            db,
            task_id,
            step_id,
            user_id
        )

        if step.status != "pending":
            raise InvalidAgentStepTransitionError(
                f"cannot satrt step from {step.status} status"
            )

        step.status = "running"
        step.started_at = datetime.now(timezone.utc)
        step.error_message = None

        db.flush()
        return step

    @classmethod
    def complete_step(
        cls,
        db: Session,
        task_id: UUID,
        step_id: UUID,
        user_id: int,
        output_data: dict[str, Any] | None = None,
    ) -> AgentStep:
        cls._get_running_task(db, task_id, user_id)

        step = cls._get_step(
            db,
            task_id,
            step_id,
            user_id,
        )

        if step.status != "running":
            raise InvalidAgentStepTransitionError(
                f"Cannot complete step from '{step.status}' status."
            )

        step.status = "completed"
        step.output_data = output_data
        step.completed_at = datetime.now(timezone.utc)

        db.flush()
        return step

    @classmethod
    def fail_step(
        cls,
        db: Session,
        task_id: UUID,
        step_id: UUID,
        user_id: int,
        error_message: str,
    ) -> AgentStep:
        cls._get_running_task(db, task_id, user_id)

        step = cls._get_step(
            db,
            task_id,
            step_id,
            user_id,
        )

        if step.status != "running":
            raise InvalidAgentStepTransitionError(
                f"Cannot fail step from '{step.status}' status."
            )

        step.status = "failed"
        step.error_message = error_message[:4000]
        step.completed_at = datetime.now(timezone.utc)

        db.flush()
        return step

    @classmethod
    def skip_step(
        cls,
        db: Session,
        task_id: UUID,
        step_id: UUID,
        user_id: int,
        reason: str | None = None,
    ) -> AgentStep:
        cls._get_running_task(db, task_id, user_id)

        step = cls._get_step(
            db,
            task_id,
            step_id,
            user_id,
        )

        if step.status != "pending":
            raise InvalidAgentStepTransitionError(
                f"Cannot skip step from '{step.status}' status."
            )

        step.status = "skipped"
        step.error_message = reason[:4000] if reason else None
        step.completed_at = datetime.now(timezone.utc)

        db.flush()
        return step

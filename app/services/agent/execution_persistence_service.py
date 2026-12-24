
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.agent_execution import AgentExecution

from app.schemas.agent_execution import (
    ExecutionContext,
    TestExecutionResult,
    FailureAnalysis,
    StoredExecutionResponse,
    ExecutionListResponse,
)
from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)
# ==========================================
# Exceptions
# ==========================================

class ExecutionPersistenceError(Exception):
    """Base execution persistence exception."""

class StoredExecutionNotFoundError(
    ExecutionPersistenceError
):
    """Execution does not exist or is not owned."""

class InvalidStoredExecutionStateError(
    ExecutionPersistenceError
):
    """Invalid execution state transition."""

# ==========================================
# Execution persistence
# ==========================================

class ExecutionPersistenceService:

    @staticmethod
    def _get_owned_task(
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
    ) -> AgentTask:

        task = db.scalar(
            select(AgentTask).where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
        )

        if task is None:

            raise StoredExecutionNotFoundError(
                "Agent task not found."
            )

        return task

    @staticmethod
    def _get_owned_execution(
        db: Session,
        *,
        user_id: int,
        execution_id: UUID,
        lock: bool = False,
    ) -> AgentExecution:

        statement = (
            select(AgentExecution)
            .join(
                AgentTask,
                AgentTask.id == AgentExecution.task_id,
            )
            .where(
                AgentExecution.id == execution_id,
                AgentTask.user_id == user_id,
            )
            .execution_options(
                populate_existing=True
            )
        )

        if lock:

            statement = statement.with_for_update(
                of=AgentExecution
            )

        execution = db.scalar(statement)

        if execution is None:

            raise StoredExecutionNotFoundError(
                "Execution not found."
            )

        return execution

    # ==========================================
    # Create execution record
    # ==========================================

    def create_execution(
        self,
        db: Session,
        *,
        user_id: int,
        context: ExecutionContext,
    ) -> AgentExecution:

        if context.user_id != user_id:

            raise StoredExecutionNotFoundError(
                "Execution context not found."
            )

        task = self._get_owned_task(
            db,
            user_id=user_id,
            task_id=context.task_id,
        )

        if (
            task.repository_id
            != context.repository_id
        ):

            raise InvalidStoredExecutionStateError(
                "Execution repository mismatch."
            )

        if task.status not in {
            "queued",
            "running",
            "completed",
        }:

            raise InvalidStoredExecutionStateError(
                "Task cannot be executed."
            )

        execution = AgentExecution(
            task_id=context.task_id,
            patch_ids=[
                str(patch.id)
                for patch in context.patches
            ],
            base_commit_sha=context.base_commit_sha,
            patch_hash = calculate_patch_fingerprint(context.patches),
            status="running",
            stdout="",
            stderr="",
            duration_seconds=0.0,
            output_truncated=False,
        )

        db.add(execution)
        db.flush()
        db.refresh(execution)

        return execution

    # ==========================================
    # Complete execution
    # ==========================================

    def complete_execution(
        self,
        db: Session,
        *,
        user_id: int,
        execution_id: UUID,
        result: TestExecutionResult,
        analysis: FailureAnalysis | None = None,
        analysis_error: str | None = None,
        error_message: str | None = None,
    ) -> StoredExecutionResponse:

        execution = self._get_owned_execution(
            db,
            user_id=user_id,
            execution_id=execution_id,
            lock=True,
        )

        if execution.status != "running":

            raise InvalidStoredExecutionStateError(
                "Execution is not running."
            )

        execution.status = result.status
        execution.exit_code = result.exit_code

        # PostgreSQL text does not support NUL bytes.
        execution.stdout = result.stdout.replace(
            "\x00", "\ufffd"
        )

        execution.stderr = result.stderr.replace(
            "\x00", "\ufffd"
        )

        execution.duration_seconds = (
            result.duration_seconds
        )

        execution.output_truncated = (
            result.output_truncated
        )

        execution.failure_analysis = (
            analysis.model_dump(mode="json")
            if analysis is not None
            else None
        )

        execution.analysis_error = analysis_error

        execution.error_message = error_message

        execution.completed_at = datetime.now(
            timezone.utc
        )

        db.flush()
        db.refresh(execution)

        return StoredExecutionResponse.model_validate(
            execution
        )

    # ==========================================
    # Get execution
    # ==========================================

    def get_execution(
        self,
        db: Session,
        *,
        user_id: int,
        execution_id: UUID,
    ) -> StoredExecutionResponse:

        execution = self._get_owned_execution(
            db,
            user_id=user_id,
            execution_id=execution_id,
        )

        return StoredExecutionResponse.model_validate(
            execution
        )

    # ==========================================
    # List task executions
    # ==========================================

    def list_executions(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> ExecutionListResponse:

        self._get_owned_task(
            db,
            user_id=user_id,
            task_id=task_id,
        )

        if not 1 <= limit <= 100 or offset < 0:

            raise ValueError(
                "Invalid pagination."
            )

        scope = (
            AgentExecution.task_id == task_id,
            AgentTask.user_id == user_id,
        )

        total = db.scalar(
            select(func.count(AgentExecution.id))
            .join(
                AgentTask,
                AgentTask.id == AgentExecution.task_id,
            )
            .where(*scope)
        ) or 0

        executions = db.scalars(
            select(AgentExecution)
            .join(
                AgentTask,
                AgentTask.id == AgentExecution.task_id,
            )
            .where(*scope)
            .order_by(
                AgentExecution.created_at.desc(),
                AgentExecution.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()

        return ExecutionListResponse(
            task_id=task_id,
            total=total,
            executions=[
                StoredExecutionResponse.model_validate(
                    execution
                )
                for execution in executions
            ],
        )

def get_execution_persistence_service():

    return ExecutionPersistenceService()
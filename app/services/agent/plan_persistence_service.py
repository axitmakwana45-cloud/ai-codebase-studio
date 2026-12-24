from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.settings import get_settings

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep

from app.schemas.agent_plan import (
    AgentPlanResponse,
    AgentPlanSummaryResponse,
    AgentPlanListResponse,
    StoredAgentPlanResponse,
    StoredPlanStepResponse,
    PlannedStep,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.plan_validator import (
    PlanValidator,
    PlanValidationError,
)

# ==========================================
# Exceptions
# ==========================================

class PlanPersistenceError(Exception):
    """Base plan persistence exception."""

class InvalidStoredPlanError(PlanPersistenceError):
    """Stored or generated plan is invalid."""

class StoredPlanNotFoundError(PlanPersistenceError):
    """Plan does not exist or is not accessible."""

# ==========================================
# Plan persistence service
# ==========================================

class PlanPersistenceService:

    """
    Store validated execution plans.

    Tasks are created with queued status.
    Steps are created with pending status.

    This service does not execute tasks and
    never commits the outer transaction.
    """

    def __init__(
        self,
        plan_validator: PlanValidator | None = None,
        max_steps: int | None = None,
    ):

        self.plan_validator = (
            plan_validator
            if plan_validator is not None
            else PlanValidator()
        )

        self.max_steps = (
            max_steps
            if max_steps is not None
            else get_settings().AGENT_MAX_STEPS
        )

        if (
            type(self.max_steps) is not int
            or self.max_steps <= 0
        ):
            raise ValueError(
                "Invalid maximum plan steps."
            )

    # ==========================================
    # Validate plan before persistence
    # ==========================================

    def _validate_plan(
        self,
        result: AgentPlanResponse,
    ) -> AgentPlanResponse:

        if not isinstance(result, AgentPlanResponse):

            raise InvalidStoredPlanError(
                "Invalid planning result."
            )

        if not result.revision_filter_applied:

            raise InvalidStoredPlanError(
                "Strict revision filtering is required."
            )

        if not result.indexed_commit_sha.strip():

            raise InvalidStoredPlanError(
                "Missing indexed repository revision."
            )

        source_ids = tuple(
            source.source_id
            for source in result.available_sources
        )

        if len(source_ids) != len(set(source_ids)):

            raise InvalidStoredPlanError(
                "Duplicate source references."
            )

        for source in result.available_sources:

            if (
                source.commit_sha
                != result.indexed_commit_sha
            ):
                raise InvalidStoredPlanError(
                    "Source revision mismatch."
                )

        try:

            validated_plan = (
                self.plan_validator.validate(
                    result.plan,
                    max_steps=self.max_steps,
                    available_source_ids=source_ids,
                )
            )

        except PlanValidationError as exc:

            raise InvalidStoredPlanError(
                "Execution plan validation failed."
            ) from exc

        return result.model_copy(
            update={
                "plan": validated_plan,
            }
        )

    # ==========================================
    # Store execution plan
    # ==========================================

    def save_plan(
        self,
        db: Session,
        *,
        user_id: int,
        result: AgentPlanResponse,
    ) -> StoredAgentPlanResponse:

        if type(user_id) is not int or user_id <= 0:

            raise ValueError("Invalid user ID.")

        result = self._validate_plan(result)

        with db.begin_nested():

            # Lock conversation while saving the plan.

            conversation = (
                ConversationService.get_active_conversation(
                    db,
                    user_id=user_id,
                    conversation_id=result.conversation_id,
                    for_update=True,
                )
            )

            if (
                conversation.repository_id
                != result.repository_id
            ):

                raise InvalidStoredPlanError(
                    "Plan repository scope mismatch."
                )

            # Create queued task.

            task = AgentTask(
                user_id=user_id,

                repository_id=result.repository_id,

                conversation_id=result.conversation_id,

                title=result.plan.title,

                prompt=result.task,

                status="queued",

                plan_data=result.model_dump(
                    mode="json"
                ),
            )

            db.add(task)

            db.flush()

            # Store planned steps without executing them.

            steps = []

            for planned_step in result.plan.steps:

                step = AgentStep(
                    task_id=task.id,

                    step_number=(
                        planned_step.step_number
                    ),

                    step_type=(
                        planned_step.tool_name
                    ),

                    status="pending",

                    input_data={
                        "title": planned_step.title,

                        "description": (
                            planned_step.description
                        ),

                        "tool_name": (
                            planned_step.tool_name
                        ),

                        "tool_arguments": (
                            planned_step.tool_arguments
                        ),

                        "source_ids": (
                            planned_step.source_ids
                        ),
                    },

                    output_data=None,
                )

                db.add(step)

                steps.append(step)

            db.flush()

            response = self._map_response(
                task=task,
                steps=steps,
            )

        return response

    # ==========================================
    # Retrieve owned task
    # ==========================================

    @staticmethod
    def _get_task(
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

        if (
            task is None
            or task.plan_data is None
        ):

            raise StoredPlanNotFoundError(
                "Execution plan not found."
            )

        return task

    # ==========================================
    # Retrieve saved plan
    # ==========================================

    def get_plan(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
    ) -> StoredAgentPlanResponse:

        task = self._get_task(
            db,
            user_id=user_id,
            task_id=task_id,
        )

        if task.conversation_id is None:

            raise StoredPlanNotFoundError(
                "Plan conversation is unavailable."
            )

        conversation = (
            ConversationService.get_conversation(
                db,
                user_id=user_id,
                conversation_id=task.conversation_id,
            )
        )

        if (
            conversation.repository_id
            != task.repository_id
        ):

            raise StoredPlanNotFoundError(
                "Execution plan not found."
            )

        steps = list(
            db.scalars(
                select(AgentStep)
                .where(
                    AgentStep.task_id == task.id,
                )
                .order_by(
                    AgentStep.step_number.asc(),
                )
            ).all()
        )

        return self._map_response(
            task=task,
            steps=steps,
        )

    # ==========================================
    # List plans by conversation
    # ==========================================

    def list_plans(
        self,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> AgentPlanListResponse:

        if not 1 <= limit <= 100:

            raise ValueError("Invalid limit.")

        if offset < 0:

            raise ValueError("Invalid offset.")

        conversation = (
            ConversationService.get_conversation(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
            )
        )

        statement = (
            select(AgentTask)
            .where(
                AgentTask.user_id == user_id,

                AgentTask.conversation_id
                == conversation_id,

                AgentTask.repository_id
                == conversation.repository_id,

                AgentTask.plan_data.is_not(None),
            )
            .order_by(
                AgentTask.created_at.desc(),
                AgentTask.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        tasks = list(
            db.scalars(statement).all()
        )

        items = [
            AgentPlanSummaryResponse(
                task_id=task.id,

                conversation_id=(
                    task.conversation_id
                ),

                repository_id=task.repository_id,

                title=task.title,

                status=task.status,

                created_at=task.created_at,

                updated_at=task.updated_at,
            )
            for task in tasks
        ]

        return AgentPlanListResponse(
            items=items,
            count=len(items),
            limit=limit,
            offset=offset,
        )

    # ==========================================
    # Map database records to public response
    # ==========================================

    @staticmethod
    def _map_response(
        *,
        task: AgentTask,
        steps: list[AgentStep],
    ) -> StoredAgentPlanResponse:

        try:

            plan = AgentPlanResponse.model_validate(
                task.plan_data
            )

            if (
                plan.repository_id
                != task.repository_id

                or plan.conversation_id
                != task.conversation_id

                or plan.task != task.prompt
            ):

                raise InvalidStoredPlanError(
                    "Stored plan scope mismatch."
                )

            public_steps = []

            for step in steps:

                if not isinstance(
                    step.input_data,
                    dict,
                ):

                    raise InvalidStoredPlanError(
                        "Invalid stored step data."
                    )

                planned_step = (
                    PlannedStep.model_validate({
                        "step_number": (
                            step.step_number
                        ),

                        **step.input_data,
                    })
                )

                if (
                    step.step_type
                    != planned_step.tool_name
                ):

                    raise InvalidStoredPlanError(
                        "Stored step type mismatch."
                    )

                public_steps.append(
                    StoredPlanStepResponse(
                        id=step.id,

                        step_number=step.step_number,

                        step_type=step.step_type,

                        status=step.status,

                        title=planned_step.title,

                        description=(
                            planned_step.description
                        ),

                        tool_name=(
                            planned_step.tool_name
                        ),

                        tool_arguments=(
                            planned_step.tool_arguments
                        ),

                        source_ids=(
                            planned_step.source_ids
                        ),

                        error_message=(
                            step.error_message
                        ),

                        started_at=step.started_at,

                        completed_at=(
                            step.completed_at
                        ),
                    )
                )

            return StoredAgentPlanResponse(
                task_id=task.id,

                conversation_id=(
                    task.conversation_id
                ),

                repository_id=task.repository_id,

                title=task.title,

                task=task.prompt,

                status=task.status,

                plan=plan,

                steps=public_steps,

                created_at=task.created_at,

                updated_at=task.updated_at,

                started_at=task.started_at,

                completed_at=task.completed_at,
            )

        except ValidationError as exc:

            raise InvalidStoredPlanError(
                "Stored plan data is invalid."
            ) from exc

# ==========================================
# Service factory
# ==========================================

def get_plan_persistence_service() -> PlanPersistenceService:

    return PlanPersistenceService()
import asyncio
import logging

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep

from app.services.agent.lifecycle_service import (
    AgentTaskLifecycleService,
    AgentTaskNotFoundError,
    InvalidAgentTaskTransitionError,
)

from app.services.agent.step_lifecycle_service import (
    AgentStepLifecycleService,
)

from app.services.agent.execution_limits import (
    AgentExecutionLimits,
    AgentTaskTimeoutError,
)

from app.services.agent.cancellation_service import (
    AgentTaskCancellationService,
    AgentTaskCancelledError,
)
from app.services.agent.tool_executor import (
    ToolExecutionContext,
    ToolExecutor,
    ToolHandlerNotConfiguredError,
)
from app.services.agent.tool_handlers import (
    get_agent_tool_executor,
)

from app.services.ai.llm_gateway import (
    LLMGateway,
    get_llm_gateway,
)

from app.services.ai.providers.base import LLMMessage


logger = logging.getLogger(__name__)


class AgentExecutionRunner:
    """
    Coordinates agent task execution.

    Responsibilities:
    - Claim queued tasks atomically.
    - Manage task and step lifecycle.
    - Execute LLM requests.
    - Enforce execution limits.
    - Handle cancellation.
    - Persist execution results.
    - Manage database transactions.
    """

    def __init__(
        self,
        llm_gateway: LLMGateway | None = None,
        tool_executor: ToolExecutor | None = None,
    ):
        self.llm_gateway = llm_gateway
        self.tool_executor = tool_executor
        self.settings = get_settings()

    @staticmethod
    def _get_task(
        db: Session,
        task_id: UUID,
        user_id: int,
    ) -> AgentTask:

        task = db.scalar(
            select(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
            .execution_options(populate_existing=True)
        )

        if task is None:
            raise AgentTaskNotFoundError(
                "Agent task not found."
            )

        return task

    def _check_execution(
        self,
        db: Session,
        task_id: UUID,
        user_id: int,
    ) -> AgentTask:

        AgentTaskCancellationService.raise_if_cancelled(
            db=db,
            task_id=task_id,
            user_id=user_id,
        )

        task = self._get_task(
            db=db,
            task_id=task_id,
            user_id=user_id,
        )

        if task.status == "cancelled":
            raise AgentTaskCancelledError(
                "Agent task was cancelled."
            )

        if task.status != "running":
            raise InvalidAgentTaskTransitionError(
                f"Cannot execute task with status "
                f"'{task.status}'."
            )

        AgentExecutionLimits.ensure_task_not_timed_out(
            task
        )

        return task

    def _remaining_timeout(
        self,
        task: AgentTask,
    ) -> float:

        started_at = task.started_at

        if started_at is None:
            raise InvalidAgentTaskTransitionError(
                "Running task has no start timestamp."
            )

        if started_at.tzinfo is None:
            started_at = started_at.replace(
                tzinfo=timezone.utc
            )

        elapsed = (
            datetime.now(timezone.utc) - started_at
        ).total_seconds()

        remaining = (
            self.settings.AGENT_TASK_TIMEOUT_SECONDS
            - elapsed
        )

        if remaining <= 0:
            raise AgentTaskTimeoutError(
                "Agent task exceeded its execution timeout."
            )

        return remaining

    @staticmethod
    def _mark_execution_failed(
        db: Session,
        task_id: UUID,
        user_id: int,
        error_message: str,
    ) -> bool:
        """
        Fail the task and clean up unfinished steps.

        Does not enforce execution timeout because cleanup
        must remain possible after a timeout.
        """

        failed = AgentTaskLifecycleService.fail_task(
            db=db,
            task_id=task_id,
            user_id=user_id,
            error_message=error_message,
        )

        if not failed:
            return False

        now = datetime.now(timezone.utc)

        db.execute(
            update(AgentStep)
            .where(
                AgentStep.task_id == task_id,
                AgentStep.status == "running",
            )
            .values(
                status="failed",
                error_message=error_message[:4000],
                completed_at=now,
            )
        )

        db.execute(
            update(AgentStep)
            .where(
                AgentStep.task_id == task_id,
                AgentStep.status == "pending",
            )
            .values(
                status="skipped",
                error_message=(
                    "Skipped because the agent task failed."
                ),
                completed_at=now,
            )
        )

        db.flush()

        return True

    async def _run_planned_task(
        self,
        db: Session,
        *,
        task: AgentTask,
        task_id: UUID,
        user_id: int,
    ) -> dict:
        if self.tool_executor is None:
            raise ToolHandlerNotConfiguredError(
                "Planned tasks require a configured tool executor."
            )

        if (
            not isinstance(task.plan_data, dict)
            or not isinstance(task.plan_data.get("plan"), dict)
        ):
            raise RuntimeError(
                "Stored task plan is invalid."
            )

        steps = list(
            db.scalars(
                select(AgentStep)
                .where(AgentStep.task_id == task_id)
                .order_by(AgentStep.step_number.asc())
            ).all()
        )

        if not steps:
            raise RuntimeError(
                "Stored task plan has no executable steps."
            )

        for step in steps:
            task = self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )
            step_id = step.id
            AgentStepLifecycleService.start_step(
                db=db,
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
            )
            db.commit()

            task = self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )
            context = ToolExecutionContext(
                db=db,
                user_id=user_id,
                repository_id=task.repository_id,
                task_id=task_id,
                step_id=step_id,
                conversation_id=task.conversation_id,
            )

            try:
                execution_result = await asyncio.wait_for(
                    self.tool_executor.execute_step(
                        context=context
                    ),
                    timeout=self._remaining_timeout(task),
                )
            except TimeoutError as exc:
                raise AgentTaskTimeoutError(
                    "Agent task exceeded its execution timeout."
                ) from exc

            self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )
            AgentStepLifecycleService.complete_step(
                db=db,
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
                output_data={
                    "tool_name": execution_result.tool_name,
                    "arguments": execution_result.arguments,
                    "output": execution_result.output,
                },
            )
            db.commit()

        AgentTaskLifecycleService.complete_task(
            db=db,
            task_id=task_id,
            user_id=user_id,
        )
        db.commit()

        return {
            "task_id": str(task_id),
            "status": "completed",
            "executed": True,
            "steps_executed": len(steps),
        }

    async def run(
        self,
        db: Session,
        *,
        task_id: UUID,
        user_id: int,
    ) -> dict:

        claimed = False

        try:
            # 1. Atomically claim the queued task.
            try:
                task = AgentTaskLifecycleService.start_task(
                    db=db,
                    task_id=task_id,
                    user_id=user_id,
                )

                db.commit()
                claimed = True

            except InvalidAgentTaskTransitionError:
                db.rollback()

                task = self._get_task(
                    db=db,
                    task_id=task_id,
                    user_id=user_id,
                )

                status = task.status
                db.rollback()

                return {
                    "task_id": str(task_id),
                    "status": status,
                    "executed": False,
                }

            # 2. Validate execution state.
            task = self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )

            if task.plan_data is not None:
                return await self._run_planned_task(
                    db,
                    task=task,
                    task_id=task_id,
                    user_id=user_id,
                )

            prompt = task.prompt

            # 3. Create the initial execution step.
            step = AgentStepLifecycleService.create_step(
                db=db,
                task_id=task_id,
                user_id=user_id,
                step_type="llm_generation",
                input_data={
                    "prompt": prompt,
                },
            )

            step_id = step.id

            AgentStepLifecycleService.start_step(
                db=db,
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
            )

            # Release task and step row locks before
            # making the external LLM request.
            db.commit()

            # 4. Prepare LLM messages.
            messages = [
                LLMMessage(
                    role="system",
                    content=(
                        "You are an AI coding assistant. "
                        "Provide accurate and concise answers. "
                        "Do not claim to have inspected repository "
                        "files or executed tools unless their "
                        "results are provided."
                    ),
                ),
                LLMMessage(
                    role="user",
                    content=prompt,
                ),
            ]

            task = self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )

            remaining_timeout = self._remaining_timeout(
                task
            )

            db.rollback()

            gateway = self.llm_gateway or get_llm_gateway()

            # 5. Execute using the user's configured model.
            try:
                response = await asyncio.wait_for(
                    gateway.generate(
                        db=db,
                        user_id=user_id,
                        messages=messages,
                    ),
                    timeout=remaining_timeout,
                )

            except TimeoutError as exc:
                raise AgentTaskTimeoutError(
                    "Agent task exceeded its execution timeout."
                ) from exc

            # End the gateway's read transaction.
            db.rollback()

            # 6. Check cancellation and timeout again.
            self._check_execution(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )

            output_data = {
                "content": response.content,
                "provider": response.provider,
                "model": response.model,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "finish_reason": response.finish_reason,
            }

            # 7. Complete the step.
            AgentStepLifecycleService.complete_step(
                db=db,
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
                output_data=output_data,
            )

            # 8. Complete the task in the same transaction.
            AgentTaskLifecycleService.complete_task(
                db=db,
                task_id=task_id,
                user_id=user_id,
            )

            db.commit()

            return {
                "task_id": str(task_id),
                "step_id": str(step_id),
                "status": "completed",
                "executed": True,
            }

        except AgentTaskCancelledError:
            db.rollback()

            return {
                "task_id": str(task_id),
                "status": "cancelled",
                "executed": claimed,
            }

        except Exception as exc:
            db.rollback()

            # Never modify a task that this runner
            # did not successfully claim.
            if not claimed:
                raise

            # Avoid storing raw provider errors that may
            # contain sensitive request information.
            error_message = (
                f"Agent execution failed: "
                f"{type(exc).__name__}"
            )

            try:
                failed = self._mark_execution_failed(
                    db=db,
                    task_id=task_id,
                    user_id=user_id,
                    error_message=error_message,
                )

                if failed:
                    db.commit()

                else:
                    task = self._get_task(
                        db=db,
                        task_id=task_id,
                        user_id=user_id,
                    )

                    status = task.status
                    db.rollback()

                    if status == "cancelled":
                        return {
                            "task_id": str(task_id),
                            "status": "cancelled",
                            "executed": True,
                        }

            except Exception:
                db.rollback()
                logger.error(
                    "Could not persist agent failure: task_id=%s",
                    task_id,
                )
                raise

            logger.error(
                "Agent execution failed: task_id=%s error_type=%s",
                task_id,
                type(exc).__name__,
            )

            raise RuntimeError(error_message) from None


def get_agent_execution_runner() -> AgentExecutionRunner:
    return AgentExecutionRunner(
        tool_executor=get_agent_tool_executor()
    )
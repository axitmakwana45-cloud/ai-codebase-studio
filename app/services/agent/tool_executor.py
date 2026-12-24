import inspect
import json

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_step import AgentStep
from app.models.agent_task import AgentTask
from app.services.agent.tool_registry import (
    ToolRegistry,
    get_tool_registry,
)


class ToolExecutionError(Exception):
    """Base error for registered tool execution."""


class ToolHandlerNotConfiguredError(ToolExecutionError):
    """A registered tool has no application handler."""


class InvalidToolOutputError(ToolExecutionError):
    """A tool handler returned output that cannot be persisted."""


class InvalidToolExecutionContextError(ToolExecutionError):
    """Execution context is invalid or incomplete."""


@dataclass(frozen=True, slots=True)
class ToolExecutionContext:
    db: Session
    user_id: int
    repository_id: int
    task_id: UUID
    step_id: UUID
    conversation_id: UUID | None = None
    github_client: Any | None = None

    def __post_init__(self):
        if self.db is None:
            raise InvalidToolExecutionContextError(
                "A database session is required."
            )

        if type(self.user_id) is not int or self.user_id <= 0:
            raise InvalidToolExecutionContextError(
                "A valid user ID is required."
            )

        if (
            type(self.repository_id) is not int
            or self.repository_id <= 0
        ):
            raise InvalidToolExecutionContextError(
                "A valid repository ID is required."
            )

        if not isinstance(self.task_id, UUID):
            raise InvalidToolExecutionContextError(
                "A valid task ID is required."
            )

        if not isinstance(self.step_id, UUID):
            raise InvalidToolExecutionContextError(
                "A valid step ID is required."
            )

        if (
            self.conversation_id is not None
            and not isinstance(self.conversation_id, UUID)
        ):
            raise InvalidToolExecutionContextError(
                "A valid conversation ID is required."
            )


@dataclass(frozen=True, slots=True)
class ToolExecutionResult:
    tool_name: str
    arguments: dict[str, Any]
    output: Any


ToolHandler = Callable[..., Any]


class ToolExecutor:
    """Validate and dispatch requests only to explicitly registered handlers."""

    def __init__(
        self,
        handlers: Mapping[str, ToolHandler] | None = None,
        *,
        registry: ToolRegistry | None = None,
    ):
        self.registry = registry or get_tool_registry()
        self.handlers = dict(handlers or {})

        for name, handler in self.handlers.items():
            self.registry.get(name)
            if not callable(handler):
                raise TypeError(
                    f"Handler for tool '{name}' must be callable."
                )

    async def execute_step(
        self,
        *,
        context: ToolExecutionContext,
    ) -> ToolExecutionResult:
        if not isinstance(context, ToolExecutionContext):
            raise InvalidToolExecutionContextError(
                "A validated tool execution context is required."
            )

        task = context.db.scalar(
            select(AgentTask).where(
                AgentTask.id == context.task_id,
                AgentTask.user_id == context.user_id,
                AgentTask.repository_id == context.repository_id,
            )
        )
        if (
            task is None
            or task.id != context.task_id
            or task.user_id != context.user_id
            or task.repository_id != context.repository_id
            or task.status != "running"
        ):
            raise InvalidToolExecutionContextError(
                "The running task is not owned by this user."
            )

        step = context.db.scalar(
            select(AgentStep).where(
                AgentStep.id == context.step_id,
                AgentStep.task_id == context.task_id,
            )
        )
        if (
            step is None
            or step.id != context.step_id
            or step.task_id != context.task_id
            or step.status != "running"
        ):
            raise InvalidToolExecutionContextError(
                "The step is not running for this task."
            )

        if not isinstance(step.input_data, dict):
            raise InvalidToolExecutionContextError(
                "The step has no valid tool input."
            )

        tool_name = step.input_data.get("tool_name")
        arguments = step.input_data.get("tool_arguments")
        if (
            not isinstance(tool_name, str)
            or tool_name != step.step_type
            or not isinstance(arguments, dict)
        ):
            raise InvalidToolExecutionContextError(
                "The step tool definition is inconsistent."
            )

        definition = self.registry.get(tool_name)
        validated_arguments = self.registry.validate_arguments(
            definition.name,
            arguments,
        )

        handler = self.handlers.get(definition.name)
        if handler is None:
            raise ToolHandlerNotConfiguredError(
                f"No handler is configured for tool '{definition.name}'."
            )

        output = handler(
            context=context,
            arguments=validated_arguments,
        )
        if inspect.isawaitable(output):
            output = await output

        try:
            output = json.loads(
                json.dumps(output, allow_nan=False)
            )
        except (TypeError, ValueError) as exc:
            raise InvalidToolOutputError(
                "Tool output must be JSON serializable."
            ) from exc

        return ToolExecutionResult(
            tool_name=definition.name,
            arguments=validated_arguments,
            output=output,
        )


__all__ = [
    "InvalidToolExecutionContextError",
    "InvalidToolOutputError",
    "ToolExecutionContext",
    "ToolExecutionError",
    "ToolExecutionResult",
    "ToolExecutor",
    "ToolHandlerNotConfiguredError",
]

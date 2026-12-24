from app.schemas.agent_plan import ExecutionPlan

from app.services.agent.tool_registry import (
    ToolRegistry,
    ToolRegistryError,
    get_tool_registry,
)

# ==========================================
# Exceptions
# ==========================================

class PlanValidationError(Exception):
    """Execution plan validation failed."""

# ==========================================
# Plan validator
# ==========================================

class PlanValidator:

    def __init__(
        self,
        tool_registry: ToolRegistry | None = None,
    ):

        self.tool_registry = (
            tool_registry
            if tool_registry is not None
            else get_tool_registry()
        )

    def validate(
        self,
        plan: ExecutionPlan,
        *,
        max_steps: int,
        available_source_ids: tuple[str, ...],
    ) -> ExecutionPlan:

        if not isinstance(plan, ExecutionPlan):

            raise PlanValidationError(
                "Invalid execution plan."
            )

        if (
            type(max_steps) is not int
            or max_steps <= 0
        ):

            raise PlanValidationError(
                "Invalid maximum step count."
            )

        if len(plan.steps) > max_steps:

            raise PlanValidationError(
                "Execution plan exceeds the "
                "maximum allowed steps."
            )

        allowed_sources = set(
            available_source_ids
        )

        # Do not mutate the original LLM-generated plan.

        validated_payload = plan.model_dump(
            mode="python"
        )

        for index, step in enumerate(plan.steps):

            unknown_sources = (
                set(step.source_ids)
                - allowed_sources
            )

            if unknown_sources:

                raise PlanValidationError(
                    f"Step {step.step_number} contains "
                    "unknown source references."
                )

            try:

                validated_arguments = (
                    self.tool_registry.validate_arguments(
                        step.tool_name,
                        step.tool_arguments,
                    )
                )

            except ToolRegistryError as exc:

                raise PlanValidationError(
                    f"Step {step.step_number}: {exc}"
                ) from exc

            validated_payload["steps"][index][
                "tool_arguments"
            ] = validated_arguments

        return ExecutionPlan.model_validate(
            validated_payload
        )

def get_plan_validator() -> PlanValidator:

    return PlanValidator()
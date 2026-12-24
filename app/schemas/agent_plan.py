from typing import Annotated,Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.rag import ContextSource
from datetime import datetime
from typing import Literal

# ==========================================
# Common field types
# ==========================================

ShortText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=255,
    ),
]

DescriptionText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2000,
    ),
]

SourceID = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=100,
    ),
]


# ==========================================
# Planning request
# ==========================================

class AgentPlanRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID

    task: str = Field(
        min_length=1,
        max_length=2000,
    )

    @field_validator("task", mode="before")
    @classmethod
    def validate_task(cls, value):

        if not isinstance(value, str):
            raise ValueError("Task must be a string.")

        value = value.strip()

        if not value:
            raise ValueError("Task cannot be empty.")

        if "\x00" in value:
            raise ValueError(
                "Task contains invalid characters."
            )

        return value


# ==========================================
# Individual execution step
# ==========================================

class PlannedStep(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    step_number: int = Field(gt=0)

    title: ShortText

    description: DescriptionText

    tool_name: ShortText

    tool_arguments: dict[str, Any]

    source_ids: list[SourceID] = Field(
        default_factory=list,
        max_length=30,
    )

    @field_validator("source_ids")
    @classmethod
    def validate_source_ids(
        cls,
        value: list[str],
    ) -> list[str]:

        if len(value) != len(set(value)):
            raise ValueError(
                "Duplicate source IDs are not allowed."
            )

        return value


# ==========================================
# LLM-generated execution plan
# ==========================================

class ExecutionPlan(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    title: ShortText

    objective: DescriptionText

    requirements: list[DescriptionText] = Field(
        min_length=1,
        max_length=20,
    )

    steps: list[PlannedStep] = Field(
        min_length=1,
    )

    assumptions: list[DescriptionText] = Field(
        default_factory=list,
        max_length=20,
    )

    risks: list[DescriptionText] = Field(
        default_factory=list,
        max_length=20,
    )

    @model_validator(mode="after")
    def validate_step_sequence(self):

        actual = [
            step.step_number
            for step in self.steps
        ]

        expected = list(
            range(1, len(self.steps) + 1)
        )

        if actual != expected:
            raise ValueError(
                "Plan steps must be sequential "
                "and start from 1."
            )

        return self


# ==========================================
# Planning service response
# ==========================================

class AgentPlanResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    conversation_id: UUID

    repository_id: int = Field(gt=0)

    task: str

    plan: ExecutionPlan

    provider: str

    model: str

    indexed_commit_sha: str

    revision_filter_applied: bool

    available_sources: list[ContextSource] = Field(
        default_factory=list,
    )

    input_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    output_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    estimated_input_tokens: int = Field(ge=0)

    finish_reason: str | None = None

    has_repository_context: bool

    context_truncated: bool

# ==========================================
# Persisted task and step responses
# ==========================================

AgentTaskStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
]

AgentStepStatus = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "skipped",
]

class StoredPlanStepResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    id: UUID

    step_number: int = Field(gt=0)

    step_type: str

    status: AgentStepStatus

    title: str

    description: str

    tool_name: str

    tool_arguments: dict[str, Any]

    source_ids: list[str]

    error_message: str | None = None

    started_at: datetime | None = None

    completed_at: datetime | None = None

class StoredAgentPlanResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    task_id: UUID

    conversation_id: UUID | None

    repository_id: int = Field(gt=0)

    title: str

    task: str

    status: AgentTaskStatus

    plan: AgentPlanResponse

    steps: list[StoredPlanStepResponse]

    created_at: datetime

    updated_at: datetime

    started_at: datetime | None = None

    completed_at: datetime | None = None

class AgentPlanSummaryResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    task_id: UUID

    conversation_id: UUID | None

    repository_id: int

    title: str

    status: AgentTaskStatus

    created_at: datetime

    updated_at: datetime

class AgentPlanListResponse(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    items: list[AgentPlanSummaryResponse]

    count: int = Field(ge=0)

    limit: int = Field(gt=0)

    offset: int = Field(ge=0)
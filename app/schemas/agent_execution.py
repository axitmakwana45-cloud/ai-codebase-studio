
from typing import Literal
from uuid import UUID
from datetime import datetime
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from app.schemas.agent_codegen import MAX_TARGET_FILES
from app.schemas.agent_patch import StoredPatchResponse


ExecutionStatus = Literal[
    "queued",
    "running",
    "passed",
    "failed",
    "timed_out",
    "cancelled",
    "error",
]


# ==========================================
# Execution request
# ==========================================

class AgentExecutionRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    patch_ids: list[UUID] = Field(
        min_length=1,
        max_length=MAX_TARGET_FILES,
    )

    @field_validator("patch_ids")
    @classmethod
    def validate_patch_ids(cls, values):

        if len(values) != len(set(values)):
            raise ValueError(
                "Duplicate patch IDs are not allowed."
            )

        return values


# ==========================================
# Validated execution context
# ==========================================

class ExecutionContext(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    task_id: UUID

    user_id: int = Field(gt=0)

    repository_id: int = Field(gt=0)

    github_repo_id: int = Field(gt=0)

    owner: str

    repository_name: str

    base_commit_sha: str = Field(
        pattern=r"^[0-9a-f]{40}$",
    )

    patches: tuple[StoredPatchResponse, ...] = Field(
        min_length=1,
        max_length=MAX_TARGET_FILES,
    )


# ==========================================
# Workspace information
# ==========================================

class WorkspaceInfo(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    execution_id: UUID

    repository_id: int = Field(gt=0)

    base_commit_sha: str = Field(
        pattern=r"^[0-9a-f]{40}$",
    )

    files_count: int = Field(ge=0)

    total_bytes: int = Field(ge=0)


# ==========================================
# Test execution result
# ==========================================

class TestExecutionResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    status: Literal[
        "passed",
        "failed",
        "timed_out",
        "cancelled",
        "error",
    ]

    exit_code: int | None = None

    stdout: str = ""

    stderr: str = ""

    duration_seconds: float = Field(ge=0)

    output_truncated: bool = False



# ==========================================
# Failure analysis
# ==========================================

class FailureAnalysis(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    summary: str = Field(
        min_length=1,
        max_length=2000,
    )

    root_cause: str = Field(
        min_length=1,
        max_length=4000,
    )

    suggested_fix: str = Field(
        min_length=1,
        max_length=4000,
    )

    affected_files: list[str] = Field(
        default_factory=list,
        max_length=20,
    )


# ==========================================
# Stored execution response
# ==========================================

class StoredExecutionResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID

    task_id: UUID

    patch_ids: list[UUID]

    base_commit_sha: str

    patch_hash: str | None = None
    
    status: ExecutionStatus

    exit_code: int | None = None

    stdout: str = ""

    stderr: str = ""

    duration_seconds: float = Field(ge=0)

    output_truncated: bool = False

    failure_analysis: FailureAnalysis | None = None

    analysis_error: str | None = None

    error_message: str | None = None

    created_at: datetime

    completed_at: datetime | None = None


# ==========================================
# Execution history
# ==========================================

class ExecutionListResponse(BaseModel):

    task_id: UUID

    total: int = Field(ge=0)

    executions: list[StoredExecutionResponse]

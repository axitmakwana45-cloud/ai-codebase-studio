
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.agent_patch import StoredPatchResponse
from app.schemas.agent_execution import StoredExecutionResponse

ApprovalStatus = Literal[
    "pending",
    "approved",
    "rejected",
    "applying",
    "applied",
    "failed",
    "stale",
]

VerificationStatus = Literal[
    "passed",
    "no_tests",
    "blocked",
]

class ApprovalCreateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    execution_id: UUID

class ApprovalReviewRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    expected_patch_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
    )

    review_comment: str | None = Field(
        default=None,
        max_length=2000,
    )

    acknowledge_no_tests: bool = False

class ApprovalRejectRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    review_comment: str | None = Field(
        default=None,
        max_length=2000,
    )

class PatchPreviewResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    task_id: UUID

    repository_id: int

    execution_id: UUID

    base_commit_sha: str

    patch_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
    )

    patches: list[StoredPatchResponse]

    files_changed: int = Field(ge=1)

    total_additions: int = Field(ge=0)

    total_deletions: int = Field(ge=0)

    execution: StoredExecutionResponse

    verification_status: VerificationStatus

    can_approve: bool

    requires_no_tests_acknowledgement: bool = False

    blocking_reasons: list[str] = Field(
        default_factory=list,
    )

    warnings: list[str] = Field(
        default_factory=list,
    )

class ApprovalResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID

    task_id: UUID

    user_id: int

    repository_id: int

    execution_id: UUID

    patch_ids: list[UUID]

    patch_hash: str

    base_commit_sha: str

    status: ApprovalStatus

    acknowledge_no_tests: bool = False

    review_comment: str | None = None

    branch_name: str | None = None

    commit_sha: str | None = None

    error_message: str | None = None

    reviewed_at: datetime | None = None

    applied_at: datetime | None = None

    created_at: datetime

    updated_at: datetime

class ApprovalApplyResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    approval_id: UUID

    task_id: UUID

    repository_id: int

    status: Literal["applied"]

    branch_name: str

    commit_sha: str

    applied_at: datetime
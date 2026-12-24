from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MAX_PATCH_BYTES = 256 * 1024
MAX_TOTAL_PATCH_BYTES = 512 * 1024
from datetime import datetime

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
)
from pydantic import field_validator

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
    MAX_TARGET_FILES,
    validate_target_path,
)
# ==========================================
# Patch statistics
# ==========================================

class PatchStatistics(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
    )

    additions: int = Field(ge=0)
    deletions: int = Field(ge=0)

# ==========================================
# Generated file patch
# ==========================================

class GeneratedFilePatch(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
    )

    file_path: str

    operation: Literal["create", "modify"]

    description: str

    original_content: str | None

    proposed_content: str

    original_content_hash: str | None

    original_blob_sha: str | None

    diff: str = Field(min_length=1)

    statistics: PatchStatistics

# ==========================================
# Generated patch set
# ==========================================

class GeneratedPatchSet(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    task_id: UUID

    step_id: UUID

    repository_id: int = Field(gt=0)

    indexed_commit_sha: str

    summary: str

    patches: tuple[GeneratedFilePatch, ...]

    provider: str

    model: str

    input_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    output_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    @property
    def files_changed(self) -> int:

        return len(self.patches)

    @property
    def total_additions(self) -> int:

        return sum(
            patch.statistics.additions
            for patch in self.patches
        )

    @property
    def total_deletions(self) -> int:

        return sum(
            patch.statistics.deletions
            for patch in self.patches
        )

# ==========================================
# Individual file validation
# ==========================================

class FileValidationResult(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    file_path: str

    conflict_free: bool

    syntax_status: Literal[
        "passed",
        "not_checked",
    ]

# ==========================================
# Final validation result
# ==========================================

class ValidatedPatchSet(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
    )

    patch_set: GeneratedPatchSet

    verified_commit_sha: str

    validation_results: tuple[
        FileValidationResult, ...
    ]

    status: Literal["validated"] = "validated"

# ==========================================
# API generation request
# ==========================================

class PatchGenerationRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    step_id: UUID

    target_files: list[str]

    def to_codegen_request(
        self,
        task_id: UUID,
    ) -> CodeGenerationRequest:

        return CodeGenerationRequest(
            task_id=task_id,
            step_id=self.step_id,
            target_files=self.target_files,
        )


# ==========================================
# Stored patch metadata
# ==========================================

class PatchReviewMetadata(BaseModel):

    model_config = ConfigDict(extra="forbid")

    summary: str

    statistics: PatchStatistics

    validation: FileValidationResult

    provider: str

    model: str


# ==========================================
# Stored patch response
# ==========================================

class StoredPatchResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    id: UUID

    task_id: UUID

    step_id: UUID

    file_path: str

    operation: Literal["create", "modify"]

    status: Literal[
        "proposed",
        "accepted",
        "rejected",
        "applied",
        "failed",
    ]

    base_commit_sha: str

    description: str

    original_content: str | None

    proposed_content: str

    original_content_hash: str | None

    original_blob_sha: str | None

    diff: str

    metadata: PatchReviewMetadata

    created_at: datetime

    updated_at: datetime


# ==========================================
# Patch list response
# ==========================================

class StoredPatchListResponse(BaseModel):

    model_config = ConfigDict(extra="forbid")

    task_id: UUID

    patches: list[StoredPatchResponse]

    count: int = Field(ge=0)

    total_additions: int = Field(ge=0)

    total_deletions: int = Field(ge=0)

class PatchGenerationRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid"
    )

    step_id: UUID

    target_files: list[str] = Field(
        min_length=1,
        max_length=MAX_TARGET_FILES,
    )

    @field_validator("target_files")
    @classmethod
    def validate_target_files(
        cls,
        values: list[str],
    ) -> list[str]:

        paths = [
            validate_target_path(path)
            for path in values
        ]

        normalized = [
            path.casefold()
            for path in paths
        ]

        if len(normalized) != len(
            set(normalized)
        ):

            raise ValueError(
                "Duplicate target files."
            )

        return paths

    def to_codegen_request(
        self,
        task_id: UUID,
    ) -> CodeGenerationRequest:

        return CodeGenerationRequest(
            task_id=task_id,
            step_id=self.step_id,
            target_files=self.target_files,
        )
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.services.agent.tool_registry import (
    validate_repository_path,
)


MAX_TARGET_FILES = 5
MAX_FILE_BYTES = 50 * 1024
MAX_TOTAL_SOURCE_BYTES = 100 * 1024
MAX_TOTAL_GENERATED_BYTES = 100 * 1024


# ==========================================
# Common validation
# ==========================================

def validate_code_content(value: str) -> str:

    if "\x00" in value:
        raise ValueError(
            "Code contains invalid characters."
        )

    if len(value.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError(
            "File content exceeds the size limit."
        )

    return value


def validate_target_path(value: str) -> str:

    path = validate_repository_path(value)

    parts = path.lower().split("/")
    filename = parts[-1]

    protected_directories = {
        ".git",
        ".github",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
    }

    if any(
        part in protected_directories
        for part in parts
    ):
        raise ValueError(
            "Protected repository path."
        )

    if (
        filename == ".env"
        or filename.startswith(".env.")
        or filename in {
            "credentials.json",
            "secrets.json",
            "id_rsa",
            "id_ed25519",
        }
        or filename.endswith(
            (".pem", ".key", ".p12", ".pfx")
        )
    ):
        raise ValueError(
            "Sensitive file modification is not allowed."
        )

    return path


# ==========================================
# Code generation request
# ==========================================

class CodeGenerationRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    task_id: UUID
    step_id: UUID

    target_files: list[str] = Field(
        min_length=1,
        max_length=MAX_TARGET_FILES,
    )

    @field_validator("target_files")
    @classmethod
    def validate_files(cls, values):

        paths = [
            validate_target_path(value)
            for value in values
        ]

        if len(paths) != len({
            path.casefold() for path in paths
        }):
            raise ValueError(
                "Duplicate target files."
            )

        return paths


# ==========================================
# Original repository file snapshot
# ==========================================

class FileSnapshot(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        frozen=True,
    )

    file_path: str

    exists: bool

    commit_sha: str = Field(min_length=1)

    blob_sha: str | None = None

    content_hash: str | None = None

    content: str | None = None

    @field_validator("file_path")
    @classmethod
    def validate_path(cls, value):

        return validate_target_path(value)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value):

        if value is None:
            return None

        return validate_code_content(value)

    @model_validator(mode="after")
    def validate_snapshot(self):

        metadata = (
            self.blob_sha,
            self.content_hash,
            self.content,
        )

        if self.exists:

            if any(
                value is None
                for value in metadata
            ):
                raise ValueError(
                    "Existing files require complete "
                    "source metadata."
                )

        elif any(
            value is not None
            for value in metadata
        ):
            raise ValueError(
                "New files cannot contain original "
                "source metadata."
            )

        return self


# ==========================================
# LLM-generated file change
# ==========================================

class GeneratedFileChange(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    file_path: str

    operation: Literal["create", "modify"]

    description: str = Field(
        min_length=1,
        max_length=2000,
    )

    content: str

    @field_validator("file_path")
    @classmethod
    def validate_path(cls, value):

        return validate_target_path(value)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value):

        return validate_code_content(value)


# ==========================================
# Structured LLM response
# ==========================================

class GeneratedCode(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
    )

    summary: str = Field(
        min_length=1,
        max_length=2000,
    )

    changes: list[GeneratedFileChange] = Field(
        min_length=1,
        max_length=MAX_TARGET_FILES,
    )

    @model_validator(mode="after")
    def validate_changes(self):

        paths = [
            change.file_path.casefold()
            for change in self.changes
        ]

        if len(paths) != len(set(paths)):
            raise ValueError(
                "Duplicate generated file changes."
            )

        total_bytes = sum(
            len(change.content.encode("utf-8"))
            for change in self.changes
        )

        if total_bytes > MAX_TOTAL_GENERATED_BYTES:
            raise ValueError(
                "Generated content exceeds total limit."
            )

        return self


# ==========================================
# Prepared change for diff generation
# ==========================================

class PreparedFileChange(BaseModel):

    model_config = ConfigDict(extra="forbid")

    file_path: str

    operation: Literal["create", "modify"]

    description: str

    original_content: str | None

    proposed_content: str

    original_content_hash: str | None

    original_blob_sha: str | None


# ==========================================
# Final code generation result
# ==========================================

class CodeGenerationResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    task_id: UUID

    step_id: UUID

    repository_id: int = Field(gt=0)

    indexed_commit_sha: str

    summary: str

    changes: list[PreparedFileChange]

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

    finish_reason: str | None = None
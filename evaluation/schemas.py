from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    model_validator,
)


class EvaluationCategory(str, Enum):

    CODE_INTELLIGENCE = "code_intelligence"

    RAG_RETRIEVAL = "rag_retrieval"

    CODEBASE_QA = "codebase_qa"

    AGENT_PLANNING = "agent_planning"

    CODE_GENERATION = "code_generation"

    AGENT_EXECUTION = "agent_execution"

    SECURITY = "security"

    PERFORMANCE = "performance"


class DifficultyLevel(str, Enum):

    EASY = "easy"

    MEDIUM = "medium"

    HARD = "hard"


class EvaluationStatus(str, Enum):

    PASSED = "passed"

    FAILED = "failed"

    ERROR = "error"

    SKIPPED = "skipped"


class DatasetSplit(str, Enum):

    DEVELOPMENT = "development"

    BENCHMARK = "benchmark"


class RepositorySnapshot(BaseModel):

    model_config = ConfigDict(extra="forbid")

    repository_full_name: str = Field(
        min_length=3,
        max_length=255,
        pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
    )

    commit_sha: str = Field(
        pattern=r"^[a-fA-F0-9]{40}$"
    )

    language: str = Field(
        min_length=1,
        max_length=50,
    )


class SourceReference(BaseModel):

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(min_length=1)

    symbol_name: str | None = None

    start_line: int | None = Field(
        default=None,
        ge=1,
    )

    end_line: int | None = Field(
        default=None,
        ge=1,
    )

    @model_validator(mode="after")
    def validate_line_range(self):

        if (
            self.start_line is None
        ) != (
            self.end_line is None
        ):

            raise ValueError(
                "Both start_line and end_line are required."
            )

        if (
            self.start_line is not None
            and self.end_line is not None
            and self.end_line < self.start_line
        ):

            raise ValueError(
                "Invalid source line range."
            )

        return self


class EvaluationCase(BaseModel):

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(
        min_length=1,
        max_length=100,
    )

    category: EvaluationCategory

    difficulty: DifficultyLevel

    split: DatasetSplit = DatasetSplit.BENCHMARK

    repository: RepositorySnapshot

    description: str = Field(min_length=1)

    input_data: dict[str, Any]

    expected_output: dict[str, Any]

    expected_sources: list[SourceReference] = Field(
        default_factory=list
    )

    tags: list[str] = Field(
        default_factory=list
    )

    ground_truth_verified: bool = False


class BenchmarkDataset(BaseModel):

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)

    version: str = Field(min_length=1)

    description: str

    category: EvaluationCategory

    cases: list[EvaluationCase] = Field(
        min_length=1
    )

    @model_validator(mode="after")
    def validate_cases(self):

        case_ids = [
            case.case_id
            for case in self.cases
        ]

        if len(case_ids) != len(set(case_ids)):

            raise ValueError(
                "Duplicate benchmark case IDs."
            )

        for case in self.cases:

            if case.category != self.category:

                raise ValueError(
                    f"Category mismatch: {case.case_id}"
                )

        return self


class MetricResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)

    value: FiniteFloat

    unit: str | None = None

    target: FiniteFloat | None = None

    higher_is_better: bool = True

    @property
    def target_met(self) -> bool | None:

        if self.target is None:

            return None

        if self.higher_is_better:

            return self.value >= self.target

        return self.value <= self.target


class EvaluationCaseResult(BaseModel):

    model_config = ConfigDict(extra="forbid")

    result_id: UUID = Field(
        default_factory=uuid4
    )

    case_id: str

    category: EvaluationCategory

    status: EvaluationStatus

    actual_output: dict[str, Any] = Field(
        default_factory=dict
    )

    metrics: list[MetricResult] = Field(
        default_factory=list
    )

    duration_ms: FiniteFloat = Field(
        ge=0
    )

    error_type: str | None = None

    error_message: str | None = None

    input_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    output_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    metadata: dict[str, Any] = Field(
        default_factory=dict
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(
            timezone.utc
        )
    )

    @model_validator(mode="after")
    def validate_result(self):

        if (
            self.status == EvaluationStatus.ERROR
            and not self.error_message
        ):

            raise ValueError(
                "Error results require an error message."
            )

        return self


class EvaluationRunMetadata(BaseModel):

    model_config = ConfigDict(extra="forbid")

    run_id: UUID = Field(
        default_factory=uuid4
    )

    evaluation_version: str

    dataset_name: str

    dataset_version: str

    dataset_sha256: str = Field(
        pattern=r"^[a-fA-F0-9]{64}$"
    )

    category: EvaluationCategory

    approach: str

    application_commit_sha: str | None = Field(
        default=None,
        pattern=r"^[a-fA-F0-9]{40}$",
    )

    llm_provider: str | None = None

    llm_model: str | None = None

    random_seed: int = 42

    configuration: dict[str, Any] = Field(
        default_factory=dict
    )

    environment: dict[str, Any] = Field(
        default_factory=dict
    )

    started_at: datetime = Field(
        default_factory=lambda: datetime.now(
            timezone.utc
        )
    )
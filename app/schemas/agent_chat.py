from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

from app.schemas.rag import ContextSource


# ==========================================
# Shared types
# ==========================================

ConversationStatus = Literal[
    "active",
    "archived",
]

MessageRole = Literal[
    "system",
    "user",
    "assistant",
    "tool",
]

CitationValidationStatus = Literal[
    "valid",
    "uncited",
    "no_context",
]

ContextAvailability = Literal[
    "available",
    "partial",
    "unavailable",
]


# ==========================================
# Conversation request schemas
# ==========================================

class ConversationCreateRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    repository_id: int = Field(
        ...,
        gt=0,
        strict=True,
    )

    title: str = Field(
        default="New conversation",
        min_length=1,
        max_length=255,
    )

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value):

        if not isinstance(value, str):
            raise ValueError(
                "Title must be a string."
            )

        value = value.strip()

        if not value:
            raise ValueError(
                "Title must not be empty."
            )

        if "\x00" in value:
            raise ValueError(
                "Title contains invalid characters."
            )

        return value


class ConversationUpdateRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    title: str = Field(
        ...,
        min_length=1,
        max_length=255,
    )

    @field_validator("title", mode="before")
    @classmethod
    def validate_title(cls, value):

        if not isinstance(value, str):
            raise ValueError(
                "Title must be a string."
            )

        value = value.strip()

        if not value:
            raise ValueError(
                "Title must not be empty."
            )

        if "\x00" in value:
            raise ValueError(
                "Title contains invalid characters."
            )

        return value


# ==========================================
# Conversation response schemas
# ==========================================

class ConversationResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID

    repository_id: int

    title: str

    status: ConversationStatus

    created_at: datetime

    updated_at: datetime


class ConversationListResponse(BaseModel):

    items: list[ConversationResponse] = Field(
        default_factory=list,
    )

    limit: int = Field(
        ...,
        ge=1,
        le=100,
    )

    offset: int = Field(
        ...,
        ge=0,
    )

    count: int = Field(
        ...,
        ge=0,
    )


# ==========================================
# Message response schemas
# ==========================================

class AgentMessageResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True,
    )

    id: UUID

    conversation_id: UUID

    role: MessageRole

    content: str

    metadata: dict[str, Any] | None = Field(
        default=None,
        validation_alias="message_metadata",
    )

    created_at: datetime


class AgentMessageListResponse(BaseModel):

    items: list[AgentMessageResponse] = Field(
        default_factory=list,
    )

    limit: int = Field(
        ...,
        ge=1,
        le=100,
    )

    offset: int = Field(
        ...,
        ge=0,
    )

    count: int = Field(
        ...,
        ge=0,
    )


# ==========================================
# Codebase Q&A request schema
# ==========================================

class AgentAskRequest(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )

    question: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        strict=True,
    )

    @field_validator("question", mode="before")
    @classmethod
    def validate_question(cls, value):

        if not isinstance(value, str):
            raise ValueError(
                "Question must be a string."
            )

        if "\x00" in value:
            raise ValueError(
                "Question contains invalid characters."
            )

        value = value.strip()

        if not value:
            raise ValueError(
                "Question must not be empty."
            )

        return value


# ==========================================
# Token usage response
# ==========================================

class AgentTokenUsageResponse(BaseModel):

    input_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    output_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    total_tokens: int | None = Field(
        default=None,
        ge=0,
    )

    estimated_input_tokens: int = Field(
        ...,
        ge=0,
    )


# ==========================================
# Context assessment response
# ==========================================

class ContextAssessmentResponse(BaseModel):

    model_config = ConfigDict(
        from_attributes=True,
    )

    status: ContextAvailability

    source_count: int = Field(
        ...,
        ge=0,
    )

    repository_context_truncated: bool

    conversation_memory_truncated: bool

    revision_filter_applied: bool


# ==========================================
# Codebase Q&A response schema
# ==========================================

class AgentAskResponse(BaseModel):

    conversation_id: UUID

    repository_id: int

    user_message_id: UUID

    assistant_message_id: UUID

    question: str

    answer: str

    provider: str

    model: str

    indexed_commit_sha: str | None

    finish_reason: str | None = None

    has_repository_context: bool

    context_truncated: bool

    revision_filter_applied: bool

    context_assessment: ContextAssessmentResponse

    citation_validation_status: CitationValidationStatus

    available_source_count: int = Field(
        ...,
        ge=0,
    )

    cited_source_count: int = Field(
        ...,
        ge=0,
    )

    cited_source_ids: list[str] = Field(
        default_factory=list,
    )

    available_sources: list[ContextSource] = Field(
        default_factory=list,
    )

    cited_sources: list[ContextSource] = Field(
        default_factory=list,
    )

    usage: AgentTokenUsageResponse


# ==========================================
# Delete response
# ==========================================

class ConversationDeleteResponse(BaseModel):

    conversation_id: UUID

    deleted: Literal[True] = True
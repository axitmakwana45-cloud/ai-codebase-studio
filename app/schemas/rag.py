
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# --------------------------------------------------
# Indexing
# --------------------------------------------------

class RepositoryIndexRequest(BaseModel):
    """
    Request to start indexing a repository.
    """

    ref: str | None = Field(
        default=None,
        description="Git branch, tag, or commit SHA to index.",
        max_length=255,
    )

    force_reindex: bool = Field(
        default=False,
        description="Whether to reindex files even if unchanged.",
    )


class RepositoryIndexJobResponse(BaseModel):
    """
    Response containing repository indexing job information.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    repository_id: int

    status: Literal[
        "queued",
        "running",
        "completed",
        "completed_with_errors",
        "failed",
    ]

    target_commit_sha: str | None = None

    files_total: int
    files_processed: int
    files_failed: int
    files_skipped: int

    chunks_created: int
    chunks_updated: int
    chunks_deleted: int

    error_message: str | None = None

    started_at: datetime | None = None
    completed_at: datetime | None = None

    created_at: datetime
    updated_at: datetime


# --------------------------------------------------
# Code chunks
# --------------------------------------------------

class CodeChunkMetadata(BaseModel):
    """
    Additional metadata associated with a code chunk.
    """

    language: str | None = None
    file_path: str | None = None
    symbol_name: str | None = None
    qualified_name: str | None = None
    chunk_type: str | None = None

    extra: dict[str, Any] = Field(default_factory=dict)


class CodeChunkResponse(BaseModel):
    """
    API representation of an indexed code chunk.
    """

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code_file_id: int

    chunk_key: str
    chunk_type: str

    symbol_name: str | None = None
    qualified_name: str | None = None

    content: str

    start_line: int
    end_line: int
    chunk_index: int

    content_hash: str
    token_count: int

    chunk_metadata: dict[str, Any] = Field(default_factory=dict)

    commit_sha: str | None = None

    embedding_model: str | None = None
    embedding_dimension: int | None = None

    embedding_status: str
    vector_sync_status: str

    created_at: datetime
    updated_at: datetime


# --------------------------------------------------
# Code retrieval / semantic search
# --------------------------------------------------

class CodeSearchRequest(BaseModel):
    """
    Request to search code inside a repository.
    """

    query: str = Field(
        min_length=1,
        max_length=2000,
        description="Natural-language or code search query.",
    )

    top_k: int = Field(
        default=8,
        ge=1,
        le=30,
        description="Maximum number of final code results.",
    )

    language: str | None = Field(
        default=None,
        max_length=50,
    )

    chunk_types: list[str] | None = None


class RetrievedCodeSource(BaseModel):
    """
    A retrieved code source with its original location.
    """

    chunk_id: UUID
    file_path: str

    symbol_name: str | None = None
    qualified_name: str | None = None

    start_line: int
    end_line: int

    content: str

    score: float | None = None


class CodeSearchResponse(BaseModel):
    """
    Response containing retrieved code sources.
    """

    repository_id: int
    query: str

    results: list[RetrievedCodeSource] = Field(
        default_factory=list,
    )


# --------------------------------------------------
# RAG context assembly
# --------------------------------------------------

class ContextSource(BaseModel):
    """
    Source reference for a code chunk included in LLM context.
    """

    source_id: str = Field(
        min_length=1,
        description="Unique source identifier, such as source_1.",
    )

    chunk_id: UUID

    file_path: str = Field(
        min_length=1,
        max_length=2000,
    )

    language: str | None = None

    symbol_name: str | None = None

    qualified_name: str | None = None

    start_line: int = Field(
        ge=1,
    )

    end_line: int = Field(
        ge=1,
    )

    score: float | None = None

    commit_sha: str | None = None


class ContextBuildResponse(BaseModel):
    """
    Final assembled context and source references
    prepared for the LLM.
    """

    context: str = Field(
        default="",
        description="Formatted code context for the LLM.",
    )

    sources: list[ContextSource] = Field(
        default_factory=list,
    )

    chunks_included: int = Field(
        default=0,
        ge=0,
    )

    context_truncated: bool = False

# --------------------------------------------------
# RAG Retrieval API
# --------------------------------------------------

class RAGRetrieveRequest(BaseModel):
    """
    Request to retrieve relevant code and build LLM context.
    """

    repository_id: int = Field(
        gt=0,
        description="Internal repository ID from PostgreSQL.",
    )

    query: str = Field(
        min_length=1,
        max_length=2000,
        description="Question about the repository codebase.",
    )

    top_k: int = Field(
        default=8,
        ge=1,
        le=30,
        description="Maximum number of code chunks to retrieve.",
    )
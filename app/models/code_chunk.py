import uuid
from datetime import datetime
from typing import Any
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    CheckConstraint
)

from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class CodeChunk(Base):
    __tablename__ = "code_chunks"

    __table_args__ = (
        UniqueConstraint(
            "code_file_id",
            "chunk_key",
            name="uq_code_chunk_file_key",
        ),
        Index(
            "ix_code_chunk_embedding_status",
            "embedding_status",
        ),
        Index(
            "ix_code_chunk_vector_sync_status",
            "vector_sync_status",
        ),
        CheckConstraint(
            "start_line >= 1 AND end_line >= start_line",
            name="ck_code_chunk_valid_lines",
        ),
        CheckConstraint(
            "token_count >= 0",
            name="ck_code_chunk_token_count",
        ),
        CheckConstraint(
            "embedding_dimension IS NULL OR embedding_dimension > 0",
            name="ck_code_chunk_embedding_dimension",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    code_file_id: Mapped[int] = mapped_column(
        ForeignKey("code_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    chunk_key: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    chunk_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    symbol_name: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
    )

    qualified_name: Mapped[str | None] = mapped_column(
        String(1024),
        nullable=True,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    start_line: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    end_line: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    chunk_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    token_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    # "metadata" is a reserved SQLAlchemy declarative attribute.
    # Therefore, use chunk_metadata as the Python attribute name.
    chunk_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata",
        JSON,
        nullable=False,
        default=dict,
    )

    commit_sha: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )

    embedding_model: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    embedding_dimension: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    embedding_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
    )

    vector_sync_status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
    )

    last_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

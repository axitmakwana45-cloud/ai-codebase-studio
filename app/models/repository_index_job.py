
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RepositoryIndexJob(Base):
    __tablename__ = "repository_index_jobs"

    __table_args__ = (
        CheckConstraint(
            "files_total >= 0 AND files_processed >= 0 "
            "AND files_failed >= 0 AND files_skipped >= 0",
            name="ck_index_job_file_counts",
        ),
        CheckConstraint(
            "chunks_created >= 0 AND chunks_updated >= 0 "
            "AND chunks_deleted >= 0",
            name="ck_index_job_chunk_counts",
        ),
        Index(
            "ix_repository_index_job_repository_status",
            "repository_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_ref: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    force_reindex: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    # queued, running, completed,
    # completed_with_errors, failed
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="queued",
    )

    target_commit_sha: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # File processing statistics
    files_total: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    files_processed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    files_failed: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    files_skipped: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    # Chunk processing statistics
    chunks_created: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    chunks_updated: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    chunks_deleted: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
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

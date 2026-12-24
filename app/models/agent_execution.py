
import uuid

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    func,
)

from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base

class AgentExecution(Base):

    __tablename__ = "agent_executions"

    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'queued', 'running', 'passed', "
            "'failed', 'timed_out', "
            "'cancelled', 'error'"
            ")",
            name="ck_agent_execution_status",
        ),
        CheckConstraint(
            "duration_seconds >= 0",
            name="ck_agent_execution_duration",
        ),
        Index(
            "ix_agent_execution_task_created",
            "task_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "agent_tasks.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    patch_ids: Mapped[list] = mapped_column(
        JSON,
        nullable=False,
    )

    base_commit_sha: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )
    patch_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="queued",
    )

    exit_code: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    stdout: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
    )

    stderr: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default="",
    )

    duration_seconds: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
    )

    output_truncated: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    failure_analysis: Mapped[dict | None] = (
        mapped_column(
            JSON,
            nullable=True,
        )
    )

    analysis_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    completed_at: Mapped[datetime | None] = (
        mapped_column(
            DateTime(timezone=True),
            nullable=True,
        )
    )
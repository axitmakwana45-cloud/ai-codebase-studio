import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent_step import AgentStep
    from app.models.agent_task import AgentTask

from typing import Any
from sqlalchemy import JSON

class AgentPatch(Base):
    __tablename__ = "agent_patches"

    __table_args__ = (
        CheckConstraint(
            "status IN ('proposed', 'accepted', 'rejected', 'applied', 'failed')",
            name="ck_agent_patch_status",
        ),
        Index(
            "ix_agent_patch_task_status",
            "task_id",
            "status",
        ),
        CheckConstraint(
            "operation IS NULL OR operation IN ('create', 'modify')",
            name="ck_agent_patch_operation",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    step_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_steps.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    file_path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    original_content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    proposed_content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    diff: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # proposed, accepted, rejected, applied, failed
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="proposed",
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

    task: Mapped["AgentTask"] = relationship(
        "AgentTask",
        back_populates="patches",
    )

    step: Mapped["AgentStep | None"] = relationship(
        "AgentStep",
        back_populates="patches",
    )

    operation: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    base_commit_sha: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    original_content_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    original_blob_sha: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    patch_metadata: Mapped[dict[str, Any] | None] = mapped_column(
        JSON(none_as_null=True),
        nullable=True,
    )
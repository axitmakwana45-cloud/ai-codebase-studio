import uuid 
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    Uuid,
    func
)

from sqlalchemy.orm import Mapped,mapped_column

from app.db.base import Base

class AgentApproval(Base):

    __tablename__ = "agent_approvals"

    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'pending', 'approved', 'rejected', "
            "'applying', 'applied', 'failed', 'stale'"
            ")",
            name="ck_agent_approval_status",
        ),
        Index(
            "ix_agent_approval_task_status",
            "task_id",
            "status",
        ),
        Index(
            "ix_agent_approval_user_status",
            "user_id",
            "status",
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
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("usermodel.id", ondelete="CASCADE"),
        nullable=False,
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
    )

    execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("agent_executions.id", ondelete="CASCADE"),
        nullable=False,
    )

    patch_ids: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
    )

    patch_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    base_commit_sha: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )

    acknowledge_no_tests: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )

    review_comment: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    branch_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    commit_sha: Mapped[str | None] = mapped_column(
        String(40),
        nullable=True,
    )

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    applied_at: Mapped[datetime | None] = mapped_column(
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
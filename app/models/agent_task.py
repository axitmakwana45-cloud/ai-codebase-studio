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

from sqlalchemy.orm import Mapped,mapped_column,relationship
from sqlalchemy import JSON
from typing import Any
from app.db.base import Base
if TYPE_CHECKING:
    from app.models.agent_step import AgentStep
    from app.models.agent_patch import AgentPatch
    from app.models.agent_conversation import AgentConversation

class AgentTask(Base):

    __tablename__ = "agent_tasks"

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','completed','failed','cancelled')",
            name = "ck_agent_task_status",
        ),
        Index(
            "ix_agent_task_user_status",
            "user_id",
            "status",
        ),
        Index(
            "ix_agent_task_repository_status",
            "repository_id",
            "status",
        ),
    )

    id : Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("usermodel.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    prompt: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )
    plan_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    # queued, running, completed, failed, cancelled
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="queued",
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

    steps: Mapped[list["AgentStep"]] = relationship(
        "AgentStep",
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    patches: Mapped[list["AgentPatch"]] = relationship(
        "AgentPatch",
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    conversation: Mapped["AgentConversation | None"] = relationship(
        "AgentConversation",
        back_populates="tasks",
    )
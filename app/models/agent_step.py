import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.agent_task import AgentTask
    from app.models.agent_patch import AgentPatch



class AgentStep(Base):
    __tablename__ = "agent_steps"

    __table_args__ = (
        CheckConstraint(
            "step_number >= 1",
            name="ck_agent_step_number",
        ),
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped')",
            name="ck_agent_step_status",
        ),
        UniqueConstraint(
            "task_id",
            "step_number",
            name="uq_agent_step_task_number",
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

    step_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Examples: analysis, planning, code_search, generation, validation
    step_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    # pending, running, completed, failed, skipped
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="pending",
    )

    input_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
    )

    output_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True,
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

    task: Mapped["AgentTask"] = relationship(
        "AgentTask",
        back_populates="steps",
    )

    patches: Mapped[list["AgentPatch"]] = relationship(
        "AgentPatch",
        back_populates="step",
    )
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Uuid,
    func,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

class AIModelConfiguration(Base):
    __tablename__ = "ai_model_configurations"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            name="uq_ai_model_configuration_user",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive', 'draft')",
            name="ck_ai_model_configuration_status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey(
            "usermodel.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    credential_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "ai_provider_credentials.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )

    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    model_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="active",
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
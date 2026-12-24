import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    Uuid,
    func,
    UniqueConstraint
)

from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

class AIProviderCredential(Base):
    __tablename__ = "ai_provider_credentials"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "provider",
            name="uq_ai_credential_user_provider",
        ),
        CheckConstraint(
            "status IN ('active', 'inactive', 'revoked', 'expired')",
            name="ck_ai_credential_status_valid",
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

    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    # Encrypted API key only.
    # Never store the original API key here.
    encrypted_api_key: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    # Provider credential status.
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
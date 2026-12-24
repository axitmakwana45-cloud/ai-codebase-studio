
import datetime

from sqlalchemy import (
    ForeignKey,
    String,
    DateTime,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class OAuthAccount(Base):
    __tablename__ = "oauth_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("usermodel.id"),
        index=True,
    )

    provider: Mapped[str] = mapped_column(
        String(50),
        default="github",
    )

    access_token: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    refresh_token: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
    )

    expires_at: Mapped[datetime.datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

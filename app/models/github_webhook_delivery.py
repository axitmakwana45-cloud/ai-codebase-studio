from datetime import datetime

from sqlalchemy import (
    DateTime,String,UniqueConstraint,func,
)

from sqlalchemy.orm import Mapped,mapped_column
from app.db.base import Base

class GithubWebhookDelivery(Base):
    __tablename__ = "github_webhook_deliveries"

    __table_args__ = (
        UniqueConstraint(
            "delivery_id",
            name = "uq_github_webhook_delivery_id",
        ),
    )

    id : Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    delivery_id : Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    event_type : Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    status : Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="received",
    )

    received_at : Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
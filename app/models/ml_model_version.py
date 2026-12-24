import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MLModelVersion(Base):

    __tablename__ = "ml_model_versions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('trained', 'active', 'archived')",
            name="ck_ml_model_version_status",
        ),
        CheckConstraint(
            "training_sample_count > 0",
            name="ck_ml_model_version_sample_count",
        ),
        Index(
            "uq_ml_model_version_active",
            "status",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    version: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )

    algorithm: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="xgboost",
    )

    artifact_path: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
    )

    artifact_sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    feature_schema_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    feature_names: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
    )

    hyperparameters: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    evaluation_metrics: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    risk_thresholds: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    training_sample_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    dataset_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="trained",
    )

    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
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
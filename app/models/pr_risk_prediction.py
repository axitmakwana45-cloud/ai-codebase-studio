import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PRRiskPrediction(Base):

    __tablename__ = "pr_risk_predictions"

    __table_args__ = (
        UniqueConstraint(
            "repository_id",
            "pr_number",
            "base_commit_sha",
            "head_commit_sha",
            "model_version_id",
            name="uq_pr_risk_prediction_snapshot",
        ),
        CheckConstraint(
            "pr_number > 0",
            name="ck_pr_risk_prediction_pr_number",
        ),
        CheckConstraint(
            "defect_probability >= 0 "
            "AND defect_probability <= 1",
            name="ck_pr_risk_prediction_probability",
        ),
        CheckConstraint(
            "risk_score >= 0 AND risk_score <= 100",
            name="ck_pr_risk_prediction_score",
        ),
        CheckConstraint(
            "risk_level IN ('low', 'medium', 'high')",
            name="ck_pr_risk_prediction_level",
        ),
        Index(
            "ix_pr_risk_prediction_repo_pr",
            "repository_id",
            "pr_number",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    repository_id: Mapped[int] = mapped_column(
        ForeignKey(
            "repositories.id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    model_version_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey(
            "ml_model_versions.id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )

    pr_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    base_commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    head_commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    defect_probability: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    risk_score: Mapped[float] = mapped_column(
        Float,
        nullable=False,
    )

    risk_level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    features: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    risk_factors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
    )

    feature_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
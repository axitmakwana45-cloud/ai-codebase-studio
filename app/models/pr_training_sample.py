import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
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


class PRTrainingSample(Base):

    __tablename__ = "pr_training_samples"

    __table_args__ = (
        UniqueConstraint(
            "github_repo_id",
            "pr_number",
            "head_commit_sha",
            name="uq_pr_training_sample_snapshot",
        ),
        CheckConstraint(
            "pr_number > 0",
            name="ck_pr_training_sample_pr_number",
        ),
        CheckConstraint(
            "additions >= 0 AND deletions >= 0 "
            "AND changed_files >= 0 AND commits_count >= 0",
            name="ck_pr_training_sample_counts",
        ),
        CheckConstraint(
            "defect_label IS NULL OR defect_label IN (0, 1)",
            name="ck_pr_training_sample_defect_label",
        ),
        CheckConstraint(
            "merged_at >= pr_created_at",
            name="ck_pr_training_sample_merge_time",
        ),
        CheckConstraint(
            "feature_cutoff_at >= pr_created_at "
            "AND feature_cutoff_at <= merged_at",
            name="ck_pr_training_sample_feature_cutoff",
        ),
        CheckConstraint(
            "observation_end_at > merged_at",
            name="ck_pr_training_sample_observation",
        ),
        CheckConstraint(
            "defect_label IS NULL OR labeled_at IS NOT NULL",
            name="ck_pr_training_sample_labeled_at",
        ),
        Index(
            "ix_pr_training_sample_repo_merged",
            "github_repo_id",
            "merged_at",
        ),
        Index(
            "ix_pr_training_sample_label",
            "defect_label",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    github_repo_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    repository_full_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    pr_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    title: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    author_login: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    base_commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    head_commit_sha: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    merge_commit_sha: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    additions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    deletions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    changed_files: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    commits_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    raw_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    features: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    feature_schema_version: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    defect_label: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    label_evidence: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
    )

    is_excluded: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )

    exclusion_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    pr_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    merged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    feature_cutoff_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    observation_end_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    labeled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    collected_at: Mapped[datetime] = mapped_column(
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
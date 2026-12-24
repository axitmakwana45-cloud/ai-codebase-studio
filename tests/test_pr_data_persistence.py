import uuid

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.pr_training_sample import PRTrainingSample

from app.services.ml.data_persistence import (
    PRDataPersistenceService,
)

@pytest.fixture
def ml_db(test_engine):

    PRTrainingSample.__table__.create(
        bind=test_engine,
        checkfirst=True,
    )

    connection = test_engine.connect()
    transaction = connection.begin()

    db = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )

    try:

        yield db

    finally:

        db.close()

        if transaction.is_active:
            transaction.rollback()

        connection.close()

@pytest.fixture
def sample():

    now = datetime.now(timezone.utc)

    merged = now - timedelta(days=100)

    return {
        "github_repo_id": (
            uuid.uuid4().int % (10**12)
        ),
        "repository_full_name": "example/project",
        "pr_number": 10,
        "title": "Update authentication",
        "base_commit_sha": "a" * 40,
        "head_commit_sha": "b" * 40,
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "commits_count": 1,
        "pr_created_at": (
            merged - timedelta(days=2)
        ),
        "merged_at": merged,
        "feature_cutoff_at": merged,
        "observation_end_at": (
            merged + timedelta(days=90)
        ),
    }

def test_save_sample(ml_db, sample):

    service = PRDataPersistenceService()

    result = service.save_sample(
        ml_db,
        sample=sample,
    )

    assert result is True

def test_duplicate_sample(ml_db, sample):

    service = PRDataPersistenceService()

    first = service.save_sample(
        ml_db,
        sample=sample,
    )

    second = service.save_sample(
        ml_db,
        sample=sample,
    )

    assert first is True
    assert second is False

def test_sample_exists(ml_db, sample):

    service = PRDataPersistenceService()

    service.save_sample(
        ml_db,
        sample=sample,
    )

    exists = service.sample_exists(
        ml_db,
        github_repo_id=sample["github_repo_id"],
        pr_number=sample["pr_number"],
        head_commit_sha=sample["head_commit_sha"],
    )

    assert exists is True

def test_save_samples(ml_db, sample):

    service = PRDataPersistenceService()

    result = service.save_samples(
        ml_db,
        samples=[sample, sample],
    )

    assert result == {
        "total": 2,
        "inserted": 1,
        "duplicates": 1,
    }

def test_duplicate_preserves_label(ml_db, sample):

    service = PRDataPersistenceService()

    labeled_sample = {
        **sample,
        "defect_label": 1,
        "labeled_at": datetime.now(timezone.utc),
    }

    service.save_sample(
        ml_db,
        sample=labeled_sample,
    )

    service.save_sample(
        ml_db,
        sample={
            **sample,
            "defect_label": None,
        },
    )

    stored = ml_db.query(
        PRTrainingSample
    ).filter_by(
        github_repo_id=sample["github_repo_id"],
        pr_number=sample["pr_number"],
        head_commit_sha=sample["head_commit_sha"],
    ).one()

    assert stored.defect_label == 1
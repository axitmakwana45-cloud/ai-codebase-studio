from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.services.ml.dataset_cleaner import (
    PRDatasetCleaner,
)

@pytest.fixture
def cleaner():

    return PRDatasetCleaner()

@pytest.fixture
def sample():

    merged_at = datetime.now(timezone.utc) - timedelta(
        days=100
    )

    return SimpleNamespace(
        github_repo_id=100,
        repository_full_name="example/project",
        pr_number=10,
        author_login="developer",
        base_commit_sha="a" * 40,
        head_commit_sha="b" * 40,
        merge_commit_sha="c" * 40,
        additions=10,
        deletions=2,
        changed_files=1,
        commits_count=1,
        pr_created_at=merged_at - timedelta(days=2),
        merged_at=merged_at,
        feature_cutoff_at=merged_at,
        observation_end_at=merged_at + timedelta(days=90),
        raw_data={
            "pull_request": {
                "number": 10,
            },
            "files": [
                {
                    "filename": "app/main.py",
                    "additions": 10,
                    "deletions": 2,
                    "patch": "@@ -1 +1 @@\n-old\n+new",
                }
            ],
            "commits": [
                {
                    "sha": "b" * 40,
                }
            ],
        },
        label_evidence={
            "candidates": [],
            "coverage_verified": False,
        },
    )

def test_valid_sample(cleaner, sample):

    result = cleaner.validate(sample)

    assert result.is_valid is True
    assert result.errors == ()

def test_invalid_repository_id(cleaner, sample):

    sample.github_repo_id = 0

    result = cleaner.validate(sample)

    assert result.is_valid is False
    assert "invalid_repository_id" in result.errors

def test_invalid_head_sha(cleaner, sample):

    sample.head_commit_sha = "invalid"

    result = cleaner.validate(sample)

    assert result.is_valid is False
    assert "invalid_head_commit_sha" in result.errors

def test_negative_additions(cleaner, sample):

    sample.additions = -10

    result = cleaner.validate(sample)

    assert result.is_valid is False
    assert "invalid_additions" in result.errors

def test_invalid_merge_timeline(cleaner, sample):

    sample.merged_at = (
        sample.pr_created_at - timedelta(days=1)
    )

    result = cleaner.validate(sample)

    assert result.is_valid is False
    assert "invalid_merge_timeline" in result.errors

def test_incomplete_observation_window(cleaner, sample):

    sample.observation_end_at = (
        datetime.now(timezone.utc) + timedelta(days=10)
    )

    result = cleaner.validate(sample)

    assert result.is_valid is False

    assert (
        "observation_window_incomplete"
        in result.errors
    )

def test_incomplete_files(cleaner, sample):

    sample.changed_files = 5

    result = cleaner.validate(sample)

    assert result.is_valid is False

    assert (
        "incomplete_file_collection"
        in result.errors
    )

def test_incomplete_commits(cleaner, sample):

    sample.commits_count = 5

    result = cleaner.validate(sample)

    assert result.is_valid is False

    assert (
        "incomplete_commit_collection"
        in result.errors
    )

def test_missing_patch_allowed(cleaner, sample):

    sample.raw_data["files"][0]["patch"] = None

    result = cleaner.validate(sample)

    assert result.is_valid is True
    assert "missing_patches:1" in result.warnings

def test_duplicate_file_path(cleaner, sample):

    sample.raw_data["files"].append(
        dict(sample.raw_data["files"][0])
    )

    sample.changed_files = 2

    result = cleaner.validate(sample)

    assert result.is_valid is False
    assert "duplicate_file_path" in result.errors

def test_missing_author_allowed(cleaner, sample):

    sample.author_login = None

    result = cleaner.validate(sample)

    assert result.is_valid is True
    assert "missing_author" in result.warnings

def test_missing_evidence_allowed(cleaner, sample):

    sample.label_evidence = {}

    result = cleaner.validate(sample)

    assert result.is_valid is True
    assert "no_candidate_evidence" in result.warnings
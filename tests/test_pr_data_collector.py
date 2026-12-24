from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from app.services.github.client import GitHubClient

from app.services.ml.data_collector import (
    PRDataCollector,
    PRDataCollectionError,
    IncompletePRDataError,
)

from app.services.ml.evidence_collector import (
    PREvidenceCollector,
)

@pytest.fixture
def client():

    return AsyncMock(spec=GitHubClient)

@pytest.fixture
def collector(client):

    return PRDataCollector(client)

@pytest.fixture
def historical_pr(collector):

    now = datetime.now(timezone.utc)

    merged = now - timedelta(
        days=collector.settings.ML_DEFECT_WINDOW_DAYS + 10
    )

    created = merged - timedelta(days=2)

    return {
        "number": 10,
        "title": "Update authentication",
        "created_at": created.isoformat(),
        "merged_at": merged.isoformat(),
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "commits": 1,
        "base": {"sha": "a" * 40},
        "head": {"sha": "b" * 40},
        "merge_commit_sha": "c" * 40,
        "user": {"login": "developer"},
    }

@pytest.mark.asyncio
async def test_collect_merged_pr(
    collector,
    client,
    historical_pr,
):

    client.get_pull_request.return_value = (
        historical_pr
    )

    client.get_pull_request_files.return_value = [
        {
            "filename": "app/auth.py",
            "status": "modified",
            "additions": 10,
            "deletions": 2,
            "changes": 12,
        }
    ]

    client.get_pull_request_commits.return_value = [
        {"sha": "b" * 40}
    ]

    sample = await collector.collect_pull_request(
        owner="example",
        repository="project",
        github_repo_id=100,
        pull_number=10,
    )

    assert sample["pr_number"] == 10
    assert sample["additions"] == 10
    assert sample["defect_label"] is None
    assert sample["features"] == {}

@pytest.mark.asyncio
async def test_unmerged_pr_rejected(
    collector,
    client,
    historical_pr,
):

    historical_pr["merged_at"] = None

    client.get_pull_request.return_value = (
        historical_pr
    )

    with pytest.raises(PRDataCollectionError):

        await collector.collect_pull_request(
            owner="example",
            repository="project",
            github_repo_id=100,
            pull_number=10,
        )

@pytest.mark.asyncio
async def test_incomplete_files_rejected(
    collector,
    client,
    historical_pr,
):

    client.get_pull_request.return_value = (
        historical_pr
    )

    client.get_pull_request_files.return_value = []

    client.get_pull_request_commits.return_value = [
        {"sha": "b" * 40}
    ]

    with pytest.raises(IncompletePRDataError):

        await collector.collect_pull_request(
            owner="example",
            repository="project",
            github_repo_id=100,
            pull_number=10,
        )

def test_find_pr_evidence(client):

    collector = PREvidenceCollector(client)

    merged_at = datetime.now(timezone.utc) - timedelta(
        days=100
    )

    sample = {
        "pr_number": 10,
        "merged_at": merged_at,
        "observation_end_at": (
            merged_at + timedelta(days=90)
        ),
    }

    evidence = [{
        "number": 20,
        "title": "Fix regression from #10",
        "body": "Authentication bug",
        "created_at": (
            merged_at + timedelta(days=5)
        ).isoformat(),
    }]

    result = collector.find_pr_evidence(
        sample=sample,
        repository_evidence=evidence,
    )

    assert len(result) == 1
    assert result[0]["referenced_pr"] == 10

def test_evidence_outside_window_rejected(client):

    collector = PREvidenceCollector(client)

    merged_at = datetime.now(timezone.utc) - timedelta(
        days=200
    )

    sample = {
        "pr_number": 10,
        "merged_at": merged_at,
        "observation_end_at": (
            merged_at + timedelta(days=90)
        ),
    }

    evidence = [{
        "number": 20,
        "title": "Fix regression from #10",
        "body": "",
        "created_at": (
            merged_at + timedelta(days=100)
        ).isoformat(),
    }]

    result = collector.find_pr_evidence(
        sample=sample,
        repository_evidence=evidence,
    )

    assert result == []
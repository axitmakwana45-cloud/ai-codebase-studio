from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.workers.ml_tasks import collect_historical_prs

def test_ml_task_registered():

    assert collect_historical_prs.name == (
        "app.workers.ml_tasks.collect_historical_prs"
    )

@patch("app.workers.ml_tasks.get_settings")
def test_missing_github_token(mock_settings):

    mock_settings.return_value = SimpleNamespace(
        ML_GITHUB_TOKEN=None,
    )

    with pytest.raises(RuntimeError):

        collect_historical_prs.run(
            "example",
            "project",
            20,
        )

@patch("app.workers.ml_tasks.PRCollectionService")
@patch("app.workers.ml_tasks.GitHubClient")
@patch("app.workers.ml_tasks.session_local")
@patch("app.workers.ml_tasks.get_settings")
def test_successful_collection(
    mock_settings,
    mock_session,
    mock_client,
    mock_service,
):

    mock_settings.return_value = SimpleNamespace(
        ML_GITHUB_TOKEN="test-token",
    )

    db = MagicMock()
    mock_session.return_value = db

    github = AsyncMock()

    mock_client.return_value.__aenter__ = AsyncMock(
        return_value=github
    )

    mock_client.return_value.__aexit__ = AsyncMock(
        return_value=None
    )

    service = mock_service.return_value

    service.collect_repository = AsyncMock(
        return_value={
            "repository": "example/project",
            "inserted": 20,
            "duplicates": 0,
        }
    )

    result = collect_historical_prs.run(
        "example",
        "project",
        20,
    )

    assert result["status"] == "completed"
    assert result["inserted"] == 20

    db.close.assert_called_once()
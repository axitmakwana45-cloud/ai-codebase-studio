from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1.agent_execution import router
from app.db.session import get_db
from app.schemas.agent_execution import (
    ExecutionListResponse,
    StoredExecutionResponse,
)
from app.services.agent.execution_persistence_service import (
    StoredExecutionNotFoundError,
    get_execution_persistence_service,
)


@pytest.fixture
def api():
    db = MagicMock()
    service = MagicMock()
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=7)
    app.dependency_overrides[get_execution_persistence_service] = lambda: service
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, db=db, service=service)
    app.dependency_overrides.clear()


def make_execution(task_id):
    return StoredExecutionResponse(
        id=uuid4(),
        task_id=task_id,
        patch_ids=[uuid4()],
        base_commit_sha="a" * 40,
        status="passed",
        exit_code=0,
        stdout="2 passed",
        duration_seconds=0.2,
        created_at=datetime.now(timezone.utc),
    )


def test_list_executions_applies_pagination_and_user_scope(api):
    task_id = uuid4()
    api.service.list_executions.return_value = ExecutionListResponse(
        task_id=task_id,
        total=1,
        executions=[make_execution(task_id)],
    )

    response = api.client.get(
        f"/api/v1/agent/tasks/{task_id}/executions?limit=5&offset=2"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    api.service.list_executions.assert_called_once_with(
        api.db,
        user_id=7,
        task_id=task_id,
        limit=5,
        offset=2,
    )


def test_get_execution_maps_missing_resource_to_404(api):
    execution_id = uuid4()
    api.service.get_execution.side_effect = StoredExecutionNotFoundError()

    response = api.client.get(
        f"/api/v1/agent/executions/{execution_id}"
    )

    assert response.status_code == 404
    api.service.get_execution.assert_called_once_with(
        api.db,
        user_id=7,
        execution_id=execution_id,
    )


def test_list_executions_rejects_invalid_page_size(api):
    response = api.client.get(
        f"/api/v1/agent/tasks/{uuid4()}/executions?limit=0"
    )

    assert response.status_code == 422
    api.service.list_executions.assert_not_called()

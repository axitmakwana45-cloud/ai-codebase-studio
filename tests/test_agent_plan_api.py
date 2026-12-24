from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.db.session import get_db

from app.api.v1.agent_plan import router

from app.services.agent.planning_service import (
    get_agent_planning_service,
    InvalidAgentPlanResponseError,
)

from app.services.agent.plan_persistence_service import (
    get_plan_persistence_service,
    StoredPlanNotFoundError,
)

from app.services.ai.llm_gateway import (
    AIModelNotConfiguredError,
)

@pytest.fixture
def dependencies():

    conversation_id = uuid4()

    task_id = uuid4()

    now = datetime.now(timezone.utc)

    generated_plan = {
        "conversation_id": conversation_id,

        "repository_id": 1,

        "task": "Fix authentication",

        "plan": {
            "title": "Fix authentication",

            "objective": "Improve authentication",

            "requirements": [
                "Fix authentication bug",
            ],

            "steps": [
                {
                    "step_number": 1,

                    "title": "Search code",

                    "description": (
                        "Inspect authentication."
                    ),

                    "tool_name": "search_code",

                    "tool_arguments": {
                        "query": "authentication",
                        "top_k": 8,
                    },

                    "source_ids": [],
                },
            ],

            "assumptions": [],

            "risks": [],
        },

        "provider": "openai",

        "model": "test-model",

        "indexed_commit_sha": "abc123",

        "revision_filter_applied": True,

        "available_sources": [],

        "estimated_input_tokens": 500,

        "has_repository_context": False,

        "context_truncated": False,
    }

    saved_plan = {
        "task_id": task_id,

        "conversation_id": conversation_id,

        "repository_id": 1,

        "title": "Fix authentication",

        "task": "Fix authentication",

        "status": "queued",

        "plan": generated_plan,

        "steps": [
            {
                "id": uuid4(),

                "step_number": 1,

                "step_type": "search_code",

                "status": "pending",

                "title": "Search code",

                "description": (
                    "Inspect authentication."
                ),

                "tool_name": "search_code",

                "tool_arguments": {
                    "query": "authentication",
                    "top_k": 8,
                },

                "source_ids": [],
            },
        ],

        "created_at": now,

        "updated_at": now,
    }

    db = MagicMock()

    planning_service = MagicMock()

    planning_service.generate_plan = AsyncMock(
        return_value=generated_plan,
    )

    persistence_service = MagicMock()

    persistence_service.save_plan.return_value = (
        saved_plan
    )

    persistence_service.get_plan.return_value = (
        saved_plan
    )

    persistence_service.list_plans.return_value = {
        "items": [
            {
                "task_id": task_id,

                "conversation_id": conversation_id,

                "repository_id": 1,

                "title": "Fix authentication",

                "status": "queued",

                "created_at": now,

                "updated_at": now,
            },
        ],

        "count": 1,

        "limit": 20,

        "offset": 0,
    }

    app = FastAPI()

    app.include_router(
        router,
        prefix="/api/v1",
    )

    app.dependency_overrides[get_db] = (
        lambda: db
    )

    app.dependency_overrides[get_current_user] = (
        lambda: SimpleNamespace(id=1)
    )

    app.dependency_overrides[
        get_agent_planning_service
    ] = lambda: planning_service

    app.dependency_overrides[
        get_plan_persistence_service
    ] = lambda: persistence_service

    with TestClient(app) as client:

        yield SimpleNamespace(
            app=app,

            client=client,

            db=db,

            conversation_id=conversation_id,

            task_id=task_id,

            planning_service=planning_service,

            persistence_service=persistence_service,
        )

    app.dependency_overrides.clear()

def create_plan(dependencies):

    return dependencies.client.post(
        "/api/v1/agent/plans",

        json={
            "conversation_id": str(
                dependencies.conversation_id
            ),

            "task": "Fix authentication",
        },
    )

def test_create_plan(dependencies):

    response = create_plan(dependencies)

    assert response.status_code == 201

    data = response.json()

    assert data["status"] == "queued"

    assert data["steps"][0]["status"] == "pending"

    dependencies.db.commit.assert_called_once()

    dependencies.planning_service.generate_plan.assert_awaited_once_with(
        dependencies.db,

        user_id=1,

        conversation_id=dependencies.conversation_id,

        task="Fix authentication",
    )

def test_get_plan(dependencies):

    response = dependencies.client.get(
        f"/api/v1/agent/plans/"
        f"{dependencies.task_id}"
    )

    assert response.status_code == 200

    assert (
        response.json()["task_id"]
        == str(dependencies.task_id)
    )

    dependencies.persistence_service.get_plan.assert_called_once_with(
        dependencies.db,

        user_id=1,

        task_id=dependencies.task_id,
    )

def test_list_plans(dependencies):

    response = dependencies.client.get(
        f"/api/v1/agent/conversations/"
        f"{dependencies.conversation_id}/plans"
    )

    assert response.status_code == 200

    assert response.json()["count"] == 1

def test_plan_not_found(dependencies):

    dependencies.persistence_service.get_plan.side_effect = (
        StoredPlanNotFoundError()
    )

    response = dependencies.client.get(
        f"/api/v1/agent/plans/"
        f"{dependencies.task_id}"
    )

    assert response.status_code == 404

def test_empty_task_rejected(dependencies):

    response = dependencies.client.post(
        "/api/v1/agent/plans",

        json={
            "conversation_id": str(
                dependencies.conversation_id
            ),

            "task": "   ",
        },
    )

    assert response.status_code == 422

    dependencies.planning_service.generate_plan.assert_not_awaited()

def test_invalid_conversation_id(dependencies):

    response = dependencies.client.post(
        "/api/v1/agent/plans",

        json={
            "conversation_id": "invalid-id",

            "task": "Fix bug",
        },
    )

    assert response.status_code == 422

def test_user_id_cannot_be_overridden(
    dependencies,
):

    response = dependencies.client.post(
        "/api/v1/agent/plans",

        json={
            "conversation_id": str(
                dependencies.conversation_id
            ),

            "task": "Fix bug",

            "user_id": 999,
        },
    )

    assert response.status_code == 422

    dependencies.planning_service.generate_plan.assert_not_awaited()

def test_ai_model_not_configured(dependencies):

    dependencies.planning_service.generate_plan.side_effect = (
        AIModelNotConfiguredError()
    )

    response = create_plan(dependencies)

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()

    dependencies.persistence_service.save_plan.assert_not_called()

def test_invalid_llm_response(dependencies):

    dependencies.planning_service.generate_plan.side_effect = (
        InvalidAgentPlanResponseError()
    )

    response = create_plan(dependencies)

    assert response.status_code == 502

    dependencies.db.rollback.assert_called_once()

    dependencies.db.commit.assert_not_called()

def test_unauthenticated_request(dependencies):

    def reject_authentication():

        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
        )

    dependencies.app.dependency_overrides[
        get_current_user
    ] = reject_authentication

    response = create_plan(dependencies)

    assert response.status_code == 401

    dependencies.planning_service.generate_plan.assert_not_awaited()

def test_invalid_pagination(dependencies):

    response = dependencies.client.get(
        f"/api/v1/agent/conversations/"
        f"{dependencies.conversation_id}/plans"
        "?limit=101"
    )

    assert response.status_code == 422
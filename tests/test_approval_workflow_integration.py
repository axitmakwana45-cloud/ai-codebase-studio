from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1 import agent_approval as api
from app.db.session import get_db
from app.schemas.agent_approval import (
    ApprovalApplyResponse,
    ApprovalResponse,
)
from app.services.agent.approval_service import (
    InvalidApprovalStateError,
)


def test_approval_api_workflow_requires_approval_before_apply(monkeypatch):
    task_id = uuid4()
    approval_id = uuid4()
    execution_id = uuid4()
    patch_id = uuid4()
    now = datetime.now(timezone.utc)
    state = SimpleNamespace(status="pending")
    db = MagicMock()
    approval_service = MagicMock()

    def approval_response():
        return ApprovalResponse(
            id=approval_id,
            task_id=task_id,
            user_id=5,
            repository_id=14,
            execution_id=execution_id,
            patch_ids=[patch_id],
            patch_hash="a" * 64,
            base_commit_sha="b" * 40,
            status=state.status,
            created_at=now,
            updated_at=now,
        )

    approval_service.create_approval.side_effect = (
        lambda *args, **kwargs: approval_response()
    )

    def approve(*args, **kwargs):
        state.status = "approved"
        return approval_response()

    approval_service.approve.side_effect = approve

    applied_response = ApprovalApplyResponse(
            approval_id=approval_id,
            task_id=task_id,
            repository_id=14,
            status="applied",
            branch_name=f"ai-agent/{approval_id.hex}",
            commit_sha="c" * 40,
            applied_at=now,
    )

    async def apply_after_approval(*args, **kwargs):
        if state.status != "approved":
            raise InvalidApprovalStateError(
                "Approval is required before application."
            )
        return applied_response

    application_service = MagicMock()
    application_service.apply = AsyncMock(
        side_effect=apply_after_approval
    )
    github_client = MagicMock()

    class GitHubClientContext:
        async def __aenter__(self):
            return github_client

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(
        api,
        "get_github_access_token",
        lambda db, *, user_id: "github-token",
    )
    monkeypatch.setattr(
        api,
        "GitHubClient",
        lambda token: GitHubClientContext(),
    )

    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=5)
    app.dependency_overrides[api.get_approval_service] = (
        lambda: approval_service
    )
    app.dependency_overrides[api.get_github_application_service] = (
        lambda: application_service
    )

    base = "/api/v1/agent"
    headers = {"X-Agent-Action": "confirmed"}

    try:
        with TestClient(app) as client:
            blocked = client.post(
                f"{base}/approvals/{approval_id}/apply",
                headers=headers,
            )
            created = client.post(
                f"{base}/tasks/{task_id}/approvals",
                json={"execution_id": str(execution_id)},
                headers=headers,
            )
            approved = client.post(
                f"{base}/approvals/{approval_id}/approve",
                json={
                    "expected_patch_hash": "a" * 64,
                    "review_comment": "Reviewed",
                    "acknowledge_no_tests": False,
                },
                headers=headers,
            )
            applied = client.post(
                f"{base}/approvals/{approval_id}/apply",
                headers=headers,
            )
    finally:
        app.dependency_overrides.clear()

    assert blocked.status_code == 409
    assert created.status_code == 201
    assert created.json()["status"] == "pending"
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert applied.status_code == 200
    assert applied.json()["status"] == "applied"
    approval_service.create_approval.assert_called_once()
    approval_service.approve.assert_called_once()
    assert application_service.apply.await_count == 2
    application_service.apply.assert_awaited_with(
        db,
        user_id=5,
        approval_id=approval_id,
        github_client=github_client,
    )

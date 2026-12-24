
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.v1 import agent_approval as api

from app.schemas.agent_approval import (
    ApprovalResponse,
    ApprovalApplyResponse,
    PatchPreviewResponse,
)

from app.schemas.agent_patch import (
    StoredPatchResponse,
    PatchReviewMetadata,
    PatchStatistics,
    FileValidationResult,
)

from app.schemas.agent_execution import (
    StoredExecutionResponse,
)

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)

from app.services.agent.approval_service import (
    ApprovalNotFoundError,
    DuplicateApprovalError,
    InvalidApprovalStateError,
    ApprovalVerificationError,
)

from app.services.agent.patch_review_service import (
    PatchReviewNotFoundError,
)

from app.services.agent.github_application_service import (
    GitHubApplicationPermissionError,
    GitHubApplicationRevisionError,
    GitHubApplicationUncertainError,
)


# ==========================================
# Constants
# ==========================================

USER_ID = 1
REPOSITORY_ID = 10

TASK_ID = uuid4()
STEP_ID = uuid4()
PATCH_ID = uuid4()
EXECUTION_ID = uuid4()
APPROVAL_ID = uuid4()

COMMIT_SHA = "a" * 40
NEW_COMMIT_SHA = "b" * 40

BASE_URL = "/api/v1/agent"

PREVIEW_URL = (
    f"{BASE_URL}/tasks/{TASK_ID}/preview"
    f"?execution_id={EXECUTION_ID}"
)

CREATE_URL = (
    f"{BASE_URL}/tasks/{TASK_ID}/approvals"
)

APPROVAL_URL = (
    f"{BASE_URL}/approvals/{APPROVAL_ID}"
)

HEADERS = {
    "X-Agent-Action": "confirmed"
}


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies(monkeypatch):

    now = datetime.now(timezone.utc)

    patch = StoredPatchResponse(
        id=PATCH_ID,
        task_id=TASK_ID,
        step_id=STEP_ID,
        file_path="app/example.py",
        operation="create",
        status="proposed",
        base_commit_sha=COMMIT_SHA,
        description="Create example file",
        original_content=None,
        proposed_content="value = 1\n",
        original_content_hash=None,
        original_blob_sha=None,
        diff=(
            "--- /dev/null\n"
            "+++ b/app/example.py\n"
            "@@ -0,0 +1 @@\n"
            "+value = 1\n"
        ),
        metadata=PatchReviewMetadata(
            summary="Create example file",
            statistics=PatchStatistics(
                additions=1,
                deletions=0,
            ),
            validation=FileValidationResult(
                file_path="app/example.py",
                conflict_free=True,
                syntax_status="passed",
            ),
            provider="openai",
            model="test-model",
        ),
        created_at=now,
        updated_at=now,
    )

    patch_hash = calculate_patch_fingerprint(
        [patch]
    )

    execution = StoredExecutionResponse(
        id=EXECUTION_ID,
        task_id=TASK_ID,
        patch_ids=[PATCH_ID],
        base_commit_sha=COMMIT_SHA,
        patch_hash=patch_hash,
        status="passed",
        exit_code=0,
        stdout="5 passed",
        stderr="",
        duration_seconds=1.5,
        output_truncated=False,
        created_at=now,
        completed_at=now,
    )

    preview = PatchPreviewResponse(
        task_id=TASK_ID,
        repository_id=REPOSITORY_ID,
        execution_id=EXECUTION_ID,
        base_commit_sha=COMMIT_SHA,
        patch_hash=patch_hash,
        patches=[patch],
        files_changed=1,
        total_additions=1,
        total_deletions=0,
        execution=execution,
        verification_status="passed",
        can_approve=True,
    )

    approval = ApprovalResponse(
        id=APPROVAL_ID,
        task_id=TASK_ID,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        execution_id=EXECUTION_ID,
        patch_ids=[PATCH_ID],
        patch_hash=patch_hash,
        base_commit_sha=COMMIT_SHA,
        status="pending",
        created_at=now,
        updated_at=now,
    )

    applied = ApprovalApplyResponse(
        approval_id=APPROVAL_ID,
        task_id=TASK_ID,
        repository_id=REPOSITORY_ID,
        status="applied",
        branch_name=f"ai-agent/{APPROVAL_ID.hex}",
        commit_sha=NEW_COMMIT_SHA,
        applied_at=now,
    )

    db = MagicMock()

    user = SimpleNamespace(id=USER_ID)

    review_service = MagicMock()

    review_service.build_preview.return_value = (
        preview
    )

    approval_service = MagicMock()

    approval_service.create_approval.return_value = (
        approval
    )

    approval_service.get_approval.return_value = (
        approval
    )

    approval_service.approve.return_value = (
        approval.model_copy(
            update={
                "status": "approved",
                "reviewed_at": now,
            }
        )
    )

    approval_service.reject.return_value = (
        approval.model_copy(
            update={
                "status": "rejected",
                "reviewed_at": now,
            }
        )
    )

    application_service = MagicMock()

    application_service.apply = AsyncMock(
        return_value=applied
    )

    application_service.reconcile = AsyncMock(
        return_value=applied
    )

    github_client = MagicMock()

    github_context = MagicMock()

    github_context.__aenter__ = AsyncMock(
        return_value=github_client
    )

    github_context.__aexit__ = AsyncMock(
        return_value=False
    )

    github_factory = MagicMock(
        return_value=github_context
    )

    token_service = MagicMock(
        return_value="mock-github-token"
    )

    monkeypatch.setattr(
        api,
        "GitHubClient",
        github_factory,
    )

    monkeypatch.setattr(
        api,
        "get_github_access_token",
        token_service,
    )

    app = FastAPI()

    app.include_router(
        api.router,
        prefix="/api/v1",
    )

    app.dependency_overrides[
        api.get_db
    ] = lambda: db

    app.dependency_overrides[
        api.get_current_user
    ] = lambda: user

    app.dependency_overrides[
        api.get_patch_review_service
    ] = lambda: review_service

    app.dependency_overrides[
        api.get_approval_service
    ] = lambda: approval_service

    app.dependency_overrides[
        api.get_github_application_service
    ] = lambda: application_service

    with TestClient(app) as client:

        yield SimpleNamespace(
            app=app,
            client=client,
            db=db,
            patch_hash=patch_hash,
            review_service=review_service,
            approval_service=approval_service,
            application_service=application_service,
            github_client=github_client,
            github_context=github_context,
            github_factory=github_factory,
            token_service=token_service,
        )

    app.dependency_overrides.clear()


def create_payload():

    return {
        "execution_id": str(EXECUTION_ID)
    }


def approve_payload(dependencies):

    return {
        "expected_patch_hash": (
            dependencies.patch_hash
        ),
        "review_comment": "Reviewed changes",
        "acknowledge_no_tests": False,
    }


# ==========================================
# Preview tests
# ==========================================

def test_preview_patches(dependencies):

    response = dependencies.client.get(
        PREVIEW_URL
    )

    assert response.status_code == 200

    body = response.json()

    assert body["can_approve"] is True
    assert body["files_changed"] == 1
    assert body["verification_status"] == "passed"

    assert body["patch_hash"] == (
        dependencies.patch_hash
    )

    dependencies.review_service.build_preview \
        .assert_called_once_with(
            dependencies.db,
            user_id=USER_ID,
            task_id=TASK_ID,
            execution_id=EXECUTION_ID,
        )

    dependencies.db.commit.assert_not_called()


def test_preview_not_found(dependencies):

    dependencies.review_service.build_preview.side_effect = (
        PatchReviewNotFoundError("Not found")
    )

    response = dependencies.client.get(
        PREVIEW_URL
    )

    assert response.status_code == 404

    dependencies.db.rollback.assert_called_once()


def test_preview_requires_execution_id(dependencies):

    response = dependencies.client.get(
        f"{BASE_URL}/tasks/{TASK_ID}/preview"
    )

    assert response.status_code == 422

    dependencies.review_service.build_preview \
        .assert_not_called()


# ==========================================
# Create approval tests
# ==========================================

def test_create_approval(dependencies):

    response = dependencies.client.post(
        CREATE_URL,
        json=create_payload(),
        headers=HEADERS,
    )

    assert response.status_code == 201
    assert response.json()["status"] == "pending"

    arguments = (
        dependencies.approval_service
        .create_approval.call_args.kwargs
    )

    assert arguments["user_id"] == USER_ID
    assert arguments["task_id"] == TASK_ID

    assert arguments["request"].execution_id == (
        EXECUTION_ID
    )

    dependencies.db.commit.assert_called_once()
    dependencies.db.rollback.assert_not_called()


def test_duplicate_approval(dependencies):

    dependencies.approval_service.create_approval.side_effect = (
        DuplicateApprovalError("Approval exists")
    )

    response = dependencies.client.post(
        CREATE_URL,
        json=create_payload(),
        headers=HEADERS,
    )

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()
    dependencies.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"execution_id": "invalid"},
        {
            "execution_id": str(EXECUTION_ID),
            "user_id": 999,
        },
    ],
)
def test_invalid_create_payload(
    dependencies,
    payload,
):

    response = dependencies.client.post(
        CREATE_URL,
        json=payload,
        headers=HEADERS,
    )

    assert response.status_code == 422

    dependencies.approval_service.create_approval \
        .assert_not_called()


# ==========================================
# Retrieve approval tests
# ==========================================

def test_get_approval(dependencies):

    response = dependencies.client.get(
        APPROVAL_URL
    )

    assert response.status_code == 200

    assert response.json()["id"] == (
        str(APPROVAL_ID)
    )

    dependencies.approval_service.get_approval \
        .assert_called_once_with(
            dependencies.db,
            user_id=USER_ID,
            approval_id=APPROVAL_ID,
        )

    dependencies.db.commit.assert_not_called()


def test_get_approval_not_found(dependencies):

    dependencies.approval_service.get_approval.side_effect = (
        ApprovalNotFoundError("Not found")
    )

    response = dependencies.client.get(
        APPROVAL_URL
    )

    assert response.status_code == 404

    dependencies.db.rollback.assert_called_once()


# ==========================================
# Approve tests
# ==========================================

def test_approve_patches(dependencies):

    response = dependencies.client.post(
        f"{APPROVAL_URL}/approve",
        json=approve_payload(dependencies),
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "approved"

    arguments = (
        dependencies.approval_service
        .approve.call_args.kwargs
    )

    assert arguments["user_id"] == USER_ID
    assert arguments["approval_id"] == APPROVAL_ID

    assert arguments["request"].expected_patch_hash == (
        dependencies.patch_hash
    )

    dependencies.db.commit.assert_called_once()


def test_approve_verification_failed(dependencies):

    dependencies.approval_service.approve.side_effect = (
        ApprovalVerificationError("Patch changed")
    )

    response = dependencies.client.post(
        f"{APPROVAL_URL}/approve",
        json=approve_payload(dependencies),
        headers=HEADERS,
    )

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()
    dependencies.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "patch_hash",
    ["invalid", "a" * 63, "z" * 64],
)
def test_invalid_patch_hash(
    dependencies,
    patch_hash,
):

    payload = approve_payload(dependencies)

    payload["expected_patch_hash"] = patch_hash

    response = dependencies.client.post(
        f"{APPROVAL_URL}/approve",
        json=payload,
        headers=HEADERS,
    )

    assert response.status_code == 422

    dependencies.approval_service.approve \
        .assert_not_called()


def test_no_tests_acknowledgement_forwarded(
    dependencies,
):

    payload = approve_payload(dependencies)

    payload["acknowledge_no_tests"] = True

    response = dependencies.client.post(
        f"{APPROVAL_URL}/approve",
        json=payload,
        headers=HEADERS,
    )

    assert response.status_code == 200

    request = (
        dependencies.approval_service
        .approve.call_args.kwargs["request"]
    )

    assert request.acknowledge_no_tests is True


# ==========================================
# Reject tests
# ==========================================

def test_reject_patches(dependencies):

    response = dependencies.client.post(
        f"{APPROVAL_URL}/reject",
        json={
            "review_comment": "Changes not required"
        },
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"

    request = (
        dependencies.approval_service
        .reject.call_args.kwargs["request"]
    )

    assert request.review_comment == (
        "Changes not required"
    )

    dependencies.db.commit.assert_called_once()


def test_reject_invalid_state(dependencies):

    dependencies.approval_service.reject.side_effect = (
        InvalidApprovalStateError("Already approved")
    )

    response = dependencies.client.post(
        f"{APPROVAL_URL}/reject",
        json={},
        headers=HEADERS,
    )

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()
    dependencies.db.commit.assert_not_called()


# ==========================================
# Apply and reconcile tests
# ==========================================

@pytest.mark.parametrize(
    "operation",
    ["apply", "reconcile"],
)
def test_github_application(
    dependencies,
    operation,
):

    response = dependencies.client.post(
        f"{APPROVAL_URL}/{operation}",
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "applied"

    assert body["commit_sha"] == NEW_COMMIT_SHA

    assert body["branch_name"] == (
        f"ai-agent/{APPROVAL_ID.hex}"
    )

    method = getattr(
        dependencies.application_service,
        operation,
    )

    method.assert_awaited_once_with(
        dependencies.db,
        user_id=USER_ID,
        approval_id=APPROVAL_ID,
        github_client=dependencies.github_client,
    )

    dependencies.token_service.assert_called_once_with(
        dependencies.db,
        user_id=USER_ID,
    )

    dependencies.github_factory.assert_called_once_with(
        "mock-github-token"
    )

    dependencies.github_context.__aexit__ \
        .assert_awaited_once()

    assert "mock-github-token" not in response.text

    # Application service owns its transactions.
    dependencies.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "exception,expected_status",
    [
        (
            GitHubApplicationPermissionError,
            403,
        ),
        (
            GitHubApplicationRevisionError,
            409,
        ),
        (
            GitHubApplicationUncertainError,
            503,
        ),
        (
            InvalidApprovalStateError,
            409,
        ),
        (
            ApprovalNotFoundError,
            404,
        ),
    ],
)
def test_application_error_mapping(
    dependencies,
    exception,
    expected_status,
):

    dependencies.application_service.apply.side_effect = (
        exception("Application failed")
    )

    response = dependencies.client.post(
        f"{APPROVAL_URL}/apply",
        headers=HEADERS,
    )

    assert response.status_code == expected_status

    dependencies.db.rollback.assert_called_once()

    dependencies.github_context.__aexit__ \
        .assert_awaited_once()


def test_github_not_connected(dependencies):

    dependencies.token_service.side_effect = (
        HTTPException(
            status_code=409,
            detail="GitHub account not connected",
        )
    )

    response = dependencies.client.post(
        f"{APPROVAL_URL}/apply",
        headers=HEADERS,
    )

    assert response.status_code == 409

    dependencies.github_factory.assert_not_called()

    dependencies.application_service.apply \
        .assert_not_awaited()


# ==========================================
# Security tests
# ==========================================

@pytest.mark.parametrize(
    "operation",
    ["create", "approve", "reject", "apply", "reconcile"],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Agent-Action": "invalid"},
    ],
)
def test_confirmation_header_required(
    dependencies,
    operation,
    headers,
):

    if operation == "create":
        url = CREATE_URL
        payload = create_payload()

    elif operation == "approve":
        url = f"{APPROVAL_URL}/approve"
        payload = approve_payload(dependencies)

    else:
        url = f"{APPROVAL_URL}/{operation}"
        payload = {}

    response = dependencies.client.post(
        url,
        json=payload,
        headers=headers,
    )

    assert response.status_code == 403

    dependencies.approval_service.create_approval \
        .assert_not_called()

    dependencies.approval_service.approve \
        .assert_not_called()

    dependencies.approval_service.reject \
        .assert_not_called()

    dependencies.application_service.apply \
        .assert_not_awaited()

    dependencies.application_service.reconcile \
        .assert_not_awaited()


@pytest.mark.parametrize(
    "method,url",
    [
        ("GET", PREVIEW_URL),
        ("GET", APPROVAL_URL),
        ("POST", CREATE_URL),
        ("POST", f"{APPROVAL_URL}/approve"),
        ("POST", f"{APPROVAL_URL}/reject"),
        ("POST", f"{APPROVAL_URL}/apply"),
        ("POST", f"{APPROVAL_URL}/reconcile"),
    ],
)
def test_authentication_required(
    dependencies,
    method,
    url,
):

    def unauthorized():

        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
        )

    dependencies.app.dependency_overrides[
        api.get_current_user
    ] = unauthorized

    kwargs = {"headers": HEADERS}

    if method == "POST":

        if url == CREATE_URL:
            kwargs["json"] = create_payload()

        elif url.endswith("/approve"):
            kwargs["json"] = approve_payload(
                dependencies
            )

        else:
            kwargs["json"] = {}

    response = dependencies.client.request(
        method,
        url,
        **kwargs,
    )

    assert response.status_code == 401

    dependencies.db.commit.assert_not_called()

    dependencies.github_factory.assert_not_called()


def test_invalid_approval_uuid(dependencies):

    response = dependencies.client.get(
        f"{BASE_URL}/approvals/invalid"
    )

    assert response.status_code == 422

    dependencies.approval_service.get_approval \
        .assert_not_called()

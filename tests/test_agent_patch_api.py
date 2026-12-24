from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import (
    AsyncMock,
    MagicMock,
)
from uuid import uuid4

import pytest

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.v1 import agent_patch as patch_api

from app.schemas.agent_patch import (
    StoredPatchResponse,
    StoredPatchListResponse,
    PatchReviewMetadata,
    PatchStatistics,
    FileValidationResult,
)

from app.services.agent.patch_persistence_service import (
    PatchNotFoundError,
    DuplicatePatchGenerationError,
)

from app.services.agent.patch_conflict_service import (
    PatchRevisionConflictError,
    PatchSyntaxError,
)


# ==========================================
# Constants
# ==========================================

TASK_ID = uuid4()
STEP_ID = uuid4()
PATCH_ID = uuid4()

USER_ID = 1

FILE_PATH = "app/main.py"

COMMIT_SHA = "a" * 40

BASE_URL = "/api/v1/agent"

GENERATE_URL = (
    f"{BASE_URL}/tasks/{TASK_ID}"
    "/patches/generate"
)

LIST_URL = (
    f"{BASE_URL}/tasks/{TASK_ID}/patches"
)

PATCH_URL = (
    f"{BASE_URL}/patches/{PATCH_ID}"
)


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def patch_response():

    now = datetime.now(
        timezone.utc
    )

    return StoredPatchResponse(
        id=PATCH_ID,
        task_id=TASK_ID,
        step_id=STEP_ID,
        file_path=FILE_PATH,
        operation="modify",
        status="proposed",
        base_commit_sha=COMMIT_SHA,
        description="Update source code",
        original_content="value = 1\n",
        proposed_content="value = 2\n",
        original_content_hash="b" * 64,
        original_blob_sha="c" * 40,
        diff=(
            "--- a/app/main.py\n"
            "+++ b/app/main.py\n"
            "@@ -1 +1 @@\n"
            "-value = 1\n"
            "+value = 2\n"
        ),
        metadata=PatchReviewMetadata(
            summary="Update value",
            statistics=PatchStatistics(
                additions=1,
                deletions=1,
            ),
            validation=FileValidationResult(
                file_path=FILE_PATH,
                conflict_free=True,
                syntax_status="passed",
            ),
            provider="openai",
            model="test-model",
        ),
        created_at=now,
        updated_at=now,
    )


@pytest.fixture
def dependencies(
    monkeypatch,
    patch_response,
):

    db = MagicMock()

    user = SimpleNamespace(
        id=USER_ID
    )

    oauth_account = SimpleNamespace(
        access_token="mock-github-token"
    )

    db.query.return_value.filter.return_value.first.return_value = (
        oauth_account
    )

    patch_list = StoredPatchListResponse(
        task_id=TASK_ID,
        patches=[patch_response],
        count=1,
        total_additions=1,
        total_deletions=1,
    )

    generation_service = MagicMock()

    generation_service.generate = AsyncMock(
        return_value=patch_list
    )

    persistence_service = MagicMock()

    persistence_service.list_patches.return_value = (
        patch_list
    )

    persistence_service.get_patch.return_value = (
        patch_response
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

    monkeypatch.setattr(
        patch_api,
        "GitHubClient",
        github_factory,
    )

    app = FastAPI()

    app.include_router(
        patch_api.router,
        prefix="/api/v1",
    )

    app.dependency_overrides[
        patch_api.get_db
    ] = lambda: db

    app.dependency_overrides[
        patch_api.get_current_user
    ] = lambda: user

    app.dependency_overrides[
        patch_api.get_patch_generation_service
    ] = lambda: generation_service

    app.dependency_overrides[
        patch_api.get_patch_persistence_service
    ] = lambda: persistence_service

    with TestClient(app) as client:

        yield SimpleNamespace(
            app=app,
            client=client,
            db=db,
            user=user,
            generation_service=generation_service,
            persistence_service=persistence_service,
            github_client=github_client,
            github_factory=github_factory,
            github_context=github_context,
        )

    app.dependency_overrides.clear()


def make_payload():

    return {
        "step_id": str(STEP_ID),
        "target_files": [
            FILE_PATH,
        ],
    }


# ==========================================
# POST generation tests
# ==========================================

def test_generate_patches(
    dependencies,
):

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 201

    body = response.json()

    assert body["count"] == 1

    assert body["task_id"] == str(TASK_ID)

    assert body["patches"][0]["status"] == (
        "proposed"
    )

    assert body["total_additions"] == 1

    dependencies.db.commit.assert_called_once()

    dependencies.db.rollback.assert_not_called()


def test_authenticated_user_scope(
    dependencies,
):

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 201

    arguments = (
        dependencies.generation_service
        .generate.call_args.kwargs
    )

    assert arguments["user_id"] == USER_ID

    assert arguments["request"].task_id == (
        TASK_ID
    )

    assert arguments["request"].step_id == (
        STEP_ID
    )

    assert arguments["request"].target_files == [
        FILE_PATH,
    ]

    assert arguments["github_client"] is (
        dependencies.github_client
    )


def test_github_client_uses_oauth_token(
    dependencies,
):

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 201

    dependencies.github_factory.assert_called_once_with(
        "mock-github-token"
    )

    dependencies.github_context.__aexit__.assert_awaited_once()

    assert "mock-github-token" not in response.text


def test_github_not_connected(
    dependencies,
):

    dependencies.db.query.return_value.filter.return_value.first.return_value = (
        None
    )

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 409

    dependencies.generation_service.generate.assert_not_awaited()

    dependencies.db.commit.assert_not_called()


def test_unauthenticated_request(
    dependencies,
):

    def unauthorized():

        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
        )

    dependencies.app.dependency_overrides[
        patch_api.get_current_user
    ] = unauthorized

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 401

    dependencies.generation_service.generate.assert_not_awaited()


def test_task_not_found(
    dependencies,
):

    dependencies.generation_service.generate.side_effect = (
        PatchNotFoundError(
            "Task not found."
        )
    )

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 404

    dependencies.db.rollback.assert_called_once()

    dependencies.db.commit.assert_not_called()


def test_duplicate_patch_generation(
    dependencies,
):

    dependencies.generation_service.generate.side_effect = (
        DuplicatePatchGenerationError(
            "Patches already exist."
        )
    )

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()

    dependencies.db.commit.assert_not_called()


def test_revision_conflict(
    dependencies,
):

    dependencies.generation_service.generate.side_effect = (
        PatchRevisionConflictError(
            "Repository revision changed."
        )
    )

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 409

    dependencies.db.rollback.assert_called_once()


def test_invalid_generated_syntax(
    dependencies,
):

    dependencies.generation_service.generate.side_effect = (
        PatchSyntaxError(
            "Invalid generated Python."
        )
    )

    response = dependencies.client.post(
        GENERATE_URL,
        json=make_payload(),
    )

    assert response.status_code == 502

    dependencies.db.rollback.assert_called_once()

    dependencies.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "target_files",
    [
        [],
        ["../secret.py"],
        ["/app/main.py"],
        [".env"],
        ["app/main.py", "app/main.py"],
        ["app/main.py", "app/Main.py"],
    ],
)
def test_invalid_target_files(
    dependencies,
    target_files,
):

    payload = make_payload()

    payload["target_files"] = target_files

    response = dependencies.client.post(
        GENERATE_URL,
        json=payload,
    )

    assert response.status_code == 422

    dependencies.generation_service.generate.assert_not_awaited()


def test_invalid_step_id(
    dependencies,
):

    payload = make_payload()

    payload["step_id"] = "invalid-uuid"

    response = dependencies.client.post(
        GENERATE_URL,
        json=payload,
    )

    assert response.status_code == 422


def test_extra_request_fields_rejected(
    dependencies,
):

    payload = make_payload()

    payload["user_id"] = 999

    response = dependencies.client.post(
        GENERATE_URL,
        json=payload,
    )

    assert response.status_code == 422

    dependencies.generation_service.generate.assert_not_awaited()


# ==========================================
# GET endpoint tests
# ==========================================

def test_list_task_patches(
    dependencies,
):

    response = dependencies.client.get(
        LIST_URL
    )

    assert response.status_code == 200

    assert response.json()["count"] == 1

    dependencies.persistence_service.list_patches.assert_called_once_with(
        dependencies.db,
        user_id=USER_ID,
        task_id=TASK_ID,
    )


def test_list_task_not_found(
    dependencies,
):

    dependencies.persistence_service.list_patches.side_effect = (
        PatchNotFoundError(
            "Task not found."
        )
    )

    response = dependencies.client.get(
        LIST_URL
    )

    assert response.status_code == 404


def test_get_individual_patch(
    dependencies,
):

    response = dependencies.client.get(
        PATCH_URL
    )

    assert response.status_code == 200

    assert response.json()["id"] == (
        str(PATCH_ID)
    )

    dependencies.persistence_service.get_patch.assert_called_once_with(
        dependencies.db,
        user_id=USER_ID,
        patch_id=PATCH_ID,
    )


def test_get_patch_not_found(
    dependencies,
):

    dependencies.persistence_service.get_patch.side_effect = (
        PatchNotFoundError(
            "Patch not found."
        )
    )

    response = dependencies.client.get(
        PATCH_URL
    )

    assert response.status_code == 404


def test_invalid_patch_uuid(
    dependencies,
):

    response = dependencies.client.get(
        f"{BASE_URL}/patches/invalid"
    )

    assert response.status_code == 422

    dependencies.persistence_service.get_patch.assert_not_called()
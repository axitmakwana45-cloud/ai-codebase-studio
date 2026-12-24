
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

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

from app.services.agent.patch_review_service import (
    PatchReviewService,
    PatchReviewNotFoundError,
    InvalidPatchReviewError,
)

from app.services.agent.patch_persistence_service import (
    PatchNotFoundError,
)

from app.services.agent.execution_persistence_service import (
    StoredExecutionNotFoundError,
)


USER_ID = 1
REPOSITORY_ID = 10
COMMIT_SHA = "a" * 40
FILE_PATH = "app/main.py"


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies():

    task_id = uuid4()
    patch_id = uuid4()
    step_id = uuid4()
    execution_id = uuid4()

    now = datetime.now(timezone.utc)

    task = SimpleNamespace(
        id=task_id,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        status="completed",
    )

    patch = StoredPatchResponse(
        id=patch_id,
        task_id=task_id,
        step_id=step_id,
        file_path=FILE_PATH,
        operation="create",
        status="proposed",
        base_commit_sha=COMMIT_SHA,
        description="Create source file",
        original_content=None,
        proposed_content="value = 1\n",
        original_content_hash=None,
        original_blob_sha=None,
        diff=(
            "--- /dev/null\n"
            "+++ b/app/main.py\n"
            "@@ -0,0 +1 @@\n"
            "+value = 1\n"
        ),
        metadata=PatchReviewMetadata(
            summary="Create source file",
            statistics=PatchStatistics(
                additions=1,
                deletions=0,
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

    execution = StoredExecutionResponse(
        id=execution_id,
        task_id=task_id,
        patch_ids=[patch_id],
        base_commit_sha=COMMIT_SHA,
        patch_hash=calculate_patch_fingerprint(
            [patch]
        ),
        status="passed",
        exit_code=0,
        stdout="5 passed",
        stderr="",
        duration_seconds=1.5,
        output_truncated=False,
        created_at=now,
        completed_at=now,
    )

    db = MagicMock()

    db.scalar.return_value = task

    patch_service = MagicMock()

    patch_service.get_patch.return_value = patch

    execution_service = MagicMock()

    execution_service.get_execution.return_value = (
        execution
    )

    service = PatchReviewService(
        patch_persistence_service=patch_service,
        execution_persistence_service=execution_service,
    )

    return SimpleNamespace(
        db=db,
        service=service,
        task=task,
        patch=patch,
        execution=execution,
        patch_service=patch_service,
        execution_service=execution_service,
    )


def build_preview(dependencies):

    return dependencies.service.build_preview(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
        execution_id=dependencies.execution.id,
    )


# ==========================================
# Successful preview
# ==========================================

def test_build_successful_preview(dependencies):

    result = build_preview(dependencies)

    assert result.task_id == dependencies.task.id

    assert result.repository_id == REPOSITORY_ID

    assert result.execution_id == (
        dependencies.execution.id
    )

    assert result.base_commit_sha == COMMIT_SHA

    assert result.files_changed == 1

    assert result.total_additions == 1

    assert result.total_deletions == 0

    assert result.verification_status == "passed"

    assert result.can_approve is True

    assert result.blocking_reasons == []

    assert result.patch_hash == (
        dependencies.execution.patch_hash
    )


def test_preview_contains_exact_execution_patches(
    dependencies,
):

    result = build_preview(dependencies)

    assert len(result.patches) == 1

    assert result.patches[0].id == (
        dependencies.patch.id
    )

    dependencies.patch_service.get_patch.assert_called_once_with(
        dependencies.db,
        user_id=USER_ID,
        patch_id=dependencies.patch.id,
    )


def test_preview_does_not_commit(dependencies):

    build_preview(dependencies)

    dependencies.db.commit.assert_not_called()

    dependencies.db.add.assert_not_called()

    dependencies.db.flush.assert_not_called()


# ==========================================
# Ownership and scope
# ==========================================

def test_task_not_found(dependencies):

    dependencies.db.scalar.return_value = None

    with pytest.raises(PatchReviewNotFoundError):

        build_preview(dependencies)

    dependencies.execution_service.get_execution.assert_not_called()


def test_execution_not_found(dependencies):

    dependencies.execution_service.get_execution.side_effect = (
        StoredExecutionNotFoundError()
    )

    with pytest.raises(PatchReviewNotFoundError):

        build_preview(dependencies)


def test_execution_task_mismatch(dependencies):

    dependencies.execution.task_id = uuid4()

    with pytest.raises(PatchReviewNotFoundError):

        build_preview(dependencies)


def test_patch_not_found(dependencies):

    dependencies.patch_service.get_patch.side_effect = (
        PatchNotFoundError()
    )

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


def test_patch_task_mismatch(dependencies):

    dependencies.patch.task_id = uuid4()

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


def test_patch_revision_mismatch(dependencies):

    dependencies.patch.base_commit_sha = "b" * 40

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


# ==========================================
# Patch set validation
# ==========================================

def test_empty_patch_set_rejected(dependencies):

    dependencies.execution.patch_ids = []

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


def test_duplicate_patch_ids_rejected(dependencies):

    dependencies.execution.patch_ids = [
        dependencies.patch.id,
        dependencies.patch.id,
    ]

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


def test_duplicate_target_paths_rejected(dependencies):

    second_patch = dependencies.patch.model_copy(
        update={"id": uuid4()}
    )

    dependencies.execution.patch_ids = [
        dependencies.patch.id,
        second_patch.id,
    ]

    dependencies.patch_service.get_patch.side_effect = [
        dependencies.patch,
        second_patch,
    ]

    with pytest.raises(InvalidPatchReviewError):

        build_preview(dependencies)


# ==========================================
# Fingerprint validation
# ==========================================

def test_missing_fingerprint_blocks_approval(
    dependencies,
):

    dependencies.execution.patch_hash = None

    result = build_preview(dependencies)

    assert result.can_approve is False

    assert any(
        "fingerprint" in reason.lower()
        for reason in result.blocking_reasons
    )


def test_changed_patch_blocks_approval(dependencies):

    dependencies.patch.proposed_content = (
        "value = 999\n"
    )

    result = build_preview(dependencies)

    assert result.can_approve is False

    assert result.patch_hash != (
        dependencies.execution.patch_hash
    )

    assert any(
        "changed" in reason.lower()
        for reason in result.blocking_reasons
    )


# ==========================================
# Execution status validation
# ==========================================

@pytest.mark.parametrize(
    "status,exit_code",
    [
        ("failed", 1),
        ("timed_out", None),
        ("cancelled", None),
        ("error", 2),
        ("error", 3),
        ("error", 4),
        ("running", None),
        ("queued", None),
        ("passed", 1),
    ],
)
def test_invalid_execution_blocks_approval(
    dependencies,
    status,
    exit_code,
):

    dependencies.execution.status = status

    dependencies.execution.exit_code = exit_code

    result = build_preview(dependencies)

    assert result.can_approve is False

    assert result.verification_status == "blocked"


def test_no_tests_requires_acknowledgement(
    dependencies,
):

    dependencies.execution.status = "error"

    dependencies.execution.exit_code = 5

    dependencies.execution.stdout = (
        "no tests ran in 0.01s"
    )

    result = build_preview(dependencies)

    assert result.verification_status == "no_tests"

    assert result.can_approve is True

    assert result.requires_no_tests_acknowledgement is True

    assert result.warnings


def test_execution_error_blocks_approval(
    dependencies,
):

    dependencies.execution.status = "error"

    dependencies.execution.exit_code = 5

    dependencies.execution.error_message = (
        "Sandbox cleanup failed."
    )

    result = build_preview(dependencies)

    assert result.can_approve is False

    assert result.verification_status == "blocked"


def test_incomplete_execution_blocks_approval(
    dependencies,
):

    dependencies.execution.completed_at = None

    result = build_preview(dependencies)

    assert result.can_approve is False


def test_truncated_output_adds_warning(dependencies):

    dependencies.execution.output_truncated = True

    result = build_preview(dependencies)

    assert result.can_approve is True

    assert any(
        "truncated" in warning.lower()
        for warning in result.warnings
    )


# ==========================================
# Task and patch lifecycle
# ==========================================

@pytest.mark.parametrize(
    "status",
    ["failed", "cancelled"],
)
def test_invalid_task_status_blocks_approval(
    dependencies,
    status,
):

    dependencies.task.status = status

    result = build_preview(dependencies)

    assert result.can_approve is False


@pytest.mark.parametrize(
    "status",
    [
        "accepted",
        "rejected",
        "applied",
        "failed",
    ],
)
def test_unavailable_patch_blocks_approval(
    dependencies,
    status,
):

    dependencies.patch.status = status

    result = build_preview(dependencies)

    assert result.can_approve is False

# ==========================================
# Approved patch revalidation
# ==========================================

def test_accepted_patch_internal_preview(dependencies):

    dependencies.patch.status = "accepted"

    result = dependencies.service.build_preview(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
        execution_id=dependencies.execution.id,
        expected_patch_status="accepted",
    )

    assert result.can_approve is True

    assert result.verification_status == "passed"

    assert result.patch_hash == (
        dependencies.execution.patch_hash
    )


def test_proposed_patch_cannot_be_applied(dependencies):

    result = dependencies.service.build_preview(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
        execution_id=dependencies.execution.id,
        expected_patch_status="accepted",
    )

    assert result.can_approve is False

    assert result.blocking_reasons


def test_invalid_expected_patch_status(dependencies):

    with pytest.raises(InvalidPatchReviewError):

        dependencies.service.build_preview(
            dependencies.db,
            user_id=USER_ID,
            task_id=dependencies.task.id,
            execution_id=dependencies.execution.id,
            expected_patch_status="applied",
        )


def test_changed_accepted_patch_blocks_application(
    dependencies,
):

    dependencies.patch.status = "accepted"

    dependencies.patch.proposed_content = (
        "value = 999\n"
    )

    result = dependencies.service.build_preview(
        dependencies.db,
        user_id=USER_ID,
        task_id=dependencies.task.id,
        execution_id=dependencies.execution.id,
        expected_patch_status="accepted",
    )

    assert result.can_approve is False

    assert result.patch_hash != (
        dependencies.execution.patch_hash
    )

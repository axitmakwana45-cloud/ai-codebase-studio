
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.models.agent_approval import AgentApproval

from app.schemas.agent_approval import (
    ApprovalCreateRequest,
    ApprovalReviewRequest,
    ApprovalRejectRequest,
)

from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    InvalidApprovalStateError,
    DuplicateApprovalError,
    ApprovalVerificationError,
)

from app.services.agent.patch_review_service import (
    PatchReviewService,
    PatchReviewNotFoundError,
    InvalidPatchReviewError,
)


USER_ID = 1
REPOSITORY_ID = 2

BASE_COMMIT_SHA = "a" * 40
PATCH_HASH = "b" * 64


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies():

    db = MagicMock()

    task = SimpleNamespace(
        id=uuid4(),
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        status="completed",
    )

    patch = SimpleNamespace(
        id=uuid4(),
        task_id=task.id,
        status="proposed",
    )

    execution_id = uuid4()

    preview = SimpleNamespace(
        task_id=task.id,
        repository_id=REPOSITORY_ID,
        execution_id=execution_id,
        patches=[patch],
        patch_hash=PATCH_HASH,
        base_commit_sha=BASE_COMMIT_SHA,
        can_approve=True,
        verification_status="passed",
        requires_no_tests_acknowledgement=False,
        blocking_reasons=[],
        warnings=[],
    )

    now = datetime.now(timezone.utc)

    approval = AgentApproval(
        id=uuid4(),
        task_id=task.id,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        execution_id=execution_id,
        patch_ids=[str(patch.id)],
        patch_hash=PATCH_HASH,
        base_commit_sha=BASE_COMMIT_SHA,
        status="pending",
        acknowledge_no_tests=False,
        review_comment=None,
        branch_name=None,
        commit_sha=None,
        error_message=None,
        reviewed_at=None,
        applied_at=None,
        created_at=now,
        updated_at=now,
    )

    review_service = MagicMock(
        spec=PatchReviewService
    )

    review_service.build_preview.return_value = (
        preview
    )

    service = ApprovalService(
        patch_review_service=review_service,
    )

    # Simulate database-generated fields for
    # newly created approval records.

    def refresh(instance):

        if instance.id is None:
            instance.id = uuid4()

        if instance.created_at is None:
            instance.created_at = now

        if instance.updated_at is None:
            instance.updated_at = now

    db.refresh.side_effect = refresh

    db.scalar.return_value = approval

    db.scalars.return_value.all.return_value = [
        patch
    ]

    return SimpleNamespace(
        db=db,
        task=task,
        patch=patch,
        preview=preview,
        approval=approval,
        execution_id=execution_id,
        review_service=review_service,
        service=service,
    )


# ==========================================
# Helpers
# ==========================================

def create_approval(d):

    d.db.scalar.side_effect = [
        d.task,
        None,
    ]

    return d.service.create_approval(
        d.db,
        user_id=USER_ID,
        task_id=d.task.id,
        request=ApprovalCreateRequest(
            execution_id=d.execution_id,
        ),
    )


def approve(d, **kwargs):

    d.db.scalar.side_effect = [
        d.approval,
        d.task,
        d.approval,
    ]

    payload = {
        "expected_patch_hash": PATCH_HASH,
        "review_comment": "Reviewed changes.",
        "acknowledge_no_tests": False,
    }

    payload.update(kwargs)

    return d.service.approve(
        d.db,
        user_id=USER_ID,
        approval_id=d.approval.id,
        request=ApprovalReviewRequest(
            **payload
        ),
    )


def reject(d):

    d.db.scalar.side_effect = [
        d.approval,
        d.task,
        d.approval,
    ]

    return d.service.reject(
        d.db,
        user_id=USER_ID,
        approval_id=d.approval.id,
        request=ApprovalRejectRequest(
            review_comment="Changes rejected.",
        ),
    )


# ==========================================
# Create approval
# ==========================================

def test_create_approval(dependencies):

    d = dependencies

    result = create_approval(d)

    assert result.status == "pending"
    assert result.task_id == d.task.id
    assert result.user_id == USER_ID

    assert result.repository_id == REPOSITORY_ID

    assert result.execution_id == d.execution_id

    assert result.patch_ids == [d.patch.id]

    assert result.patch_hash == PATCH_HASH

    assert result.base_commit_sha == (
        BASE_COMMIT_SHA
    )

    assert result.acknowledge_no_tests is False

    d.db.add.assert_called_once()
    d.db.flush.assert_called_once()
    d.db.refresh.assert_called_once()

    d.db.commit.assert_not_called()

    # Preview is rebuilt after locking patches.

    assert (
        d.review_service.build_preview.call_count
        == 2
    )


def test_create_approval_task_not_found(
    dependencies,
):

    d = dependencies

    d.db.scalar.return_value = None

    with pytest.raises(ApprovalNotFoundError):

        d.service.create_approval(
            d.db,
            user_id=USER_ID,
            task_id=d.task.id,
            request=ApprovalCreateRequest(
                execution_id=d.execution_id,
            ),
        )

    d.db.add.assert_not_called()

    d.review_service.build_preview.assert_not_called()


def test_duplicate_approval(dependencies):

    d = dependencies

    d.db.scalar.side_effect = [
        d.task,
        uuid4(),
    ]

    with pytest.raises(DuplicateApprovalError):

        d.service.create_approval(
            d.db,
            user_id=USER_ID,
            task_id=d.task.id,
            request=ApprovalCreateRequest(
                execution_id=d.execution_id,
            ),
        )

    d.db.add.assert_not_called()

    d.review_service.build_preview.assert_not_called()


def test_blocked_preview_prevents_approval_creation(
    dependencies,
):

    d = dependencies

    d.preview.can_approve = False

    d.preview.blocking_reasons = [
        "Execution failed."
    ]

    with pytest.raises(
        ApprovalVerificationError,
        match="Execution failed",
    ):

        create_approval(d)

    d.db.add.assert_not_called()


def test_changed_patch_set_during_creation(
    dependencies,
):

    d = dependencies

    changed_preview = SimpleNamespace(
        **vars(d.preview)
    )

    changed_preview.patches = [
        SimpleNamespace(
            id=uuid4(),
            status="proposed",
        )
    ]

    d.review_service.build_preview.side_effect = [
        d.preview,
        changed_preview,
    ]

    with pytest.raises(
        ApprovalVerificationError,
        match="patch set changed",
    ):

        create_approval(d)

    d.db.add.assert_not_called()


def test_missing_review_resource(dependencies):

    d = dependencies

    d.review_service.build_preview.side_effect = (
        PatchReviewNotFoundError(
            "Execution not found."
        )
    )

    with pytest.raises(ApprovalNotFoundError):

        create_approval(d)

    d.db.add.assert_not_called()


def test_invalid_review_resource(dependencies):

    d = dependencies

    d.review_service.build_preview.side_effect = (
        InvalidPatchReviewError(
            "Invalid execution."
        )
    )

    with pytest.raises(ApprovalVerificationError):

        create_approval(d)

    d.db.add.assert_not_called()


# ==========================================
# Retrieve approval
# ==========================================

def test_get_approval(dependencies):

    d = dependencies

    result = d.service.get_approval(
        d.db,
        user_id=USER_ID,
        approval_id=d.approval.id,
    )

    assert result.id == d.approval.id

    assert result.status == "pending"

    d.db.commit.assert_not_called()


def test_get_approval_not_found(dependencies):

    d = dependencies

    d.db.scalar.return_value = None

    with pytest.raises(ApprovalNotFoundError):

        d.service.get_approval(
            d.db,
            user_id=USER_ID,
            approval_id=uuid4(),
        )


# ==========================================
# Approve patches
# ==========================================

def test_approve_patches(dependencies):

    d = dependencies

    result = approve(d)

    assert result.status == "approved"

    assert d.approval.status == "approved"

    assert d.patch.status == "accepted"

    assert result.reviewed_at is not None

    assert result.review_comment == (
        "Reviewed changes."
    )

    assert result.acknowledge_no_tests is False

    d.db.flush.assert_called_once()

    d.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "approval_status",
    [
        "approved",
        "rejected",
        "applying",
        "applied",
        "failed",
        "stale",
    ],
)
def test_only_pending_approval_can_be_approved(
    dependencies,
    approval_status,
):

    d = dependencies

    d.approval.status = approval_status

    with pytest.raises(InvalidApprovalStateError):

        approve(d)

    assert d.patch.status == "proposed"

    d.db.flush.assert_not_called()


def test_approve_wrong_fingerprint(dependencies):

    d = dependencies

    with pytest.raises(
        ApprovalVerificationError,
        match="fingerprint",
    ):

        approve(
            d,
            expected_patch_hash="c" * 64,
        )

    assert d.approval.status == "pending"

    assert d.patch.status == "proposed"

    d.db.flush.assert_not_called()


def test_approve_changed_patch_contents(
    dependencies,
):

    d = dependencies

    d.preview.patch_hash = "c" * 64

    with pytest.raises(
        ApprovalVerificationError,
        match="contents have changed",
    ):

        approve(d)

    assert d.patch.status == "proposed"


def test_approve_changed_base_commit(
    dependencies,
):

    d = dependencies

    d.preview.base_commit_sha = "c" * 40

    with pytest.raises(
        ApprovalVerificationError,
        match="Base commit",
    ):

        approve(d)

    assert d.approval.status == "pending"


def test_approve_changed_patch_set(dependencies):

    d = dependencies

    d.preview.patches = [
        SimpleNamespace(
            id=uuid4(),
            status="proposed",
        )
    ]

    with pytest.raises(
        ApprovalVerificationError,
        match="patch set has changed",
    ):

        approve(d)

    assert d.patch.status == "proposed"


def test_approve_failed_execution(dependencies):

    d = dependencies

    d.preview.can_approve = False

    d.preview.blocking_reasons = [
        "Execution failed."
    ]

    with pytest.raises(ApprovalVerificationError):

        approve(d)

    assert d.approval.status == "pending"


def test_approve_no_tests_requires_acknowledgement(
    dependencies,
):

    d = dependencies

    d.preview.verification_status = "no_tests"

    d.preview.requires_no_tests_acknowledgement = (
        True
    )

    with pytest.raises(
        ApprovalVerificationError,
        match="acknowledgement",
    ):

        approve(d)

    assert d.approval.status == "pending"

    assert d.patch.status == "proposed"


def test_approve_no_tests_with_acknowledgement(
    dependencies,
):

    d = dependencies

    d.preview.verification_status = "no_tests"

    d.preview.requires_no_tests_acknowledgement = (
        True
    )

    result = approve(
        d,
        acknowledge_no_tests=True,
    )

    assert result.status == "approved"

    assert result.acknowledge_no_tests is True

    assert d.patch.status == "accepted"


def test_acknowledgement_not_required_for_passed_tests(
    dependencies,
):

    d = dependencies

    result = approve(
        d,
        acknowledge_no_tests=True,
    )

    assert result.status == "approved"

    assert result.acknowledge_no_tests is False


@pytest.mark.parametrize(
    "patch_status",
    [
        "accepted",
        "rejected",
        "applied",
        "failed",
    ],
)
def test_approve_requires_proposed_patches(
    dependencies,
    patch_status,
):

    d = dependencies

    d.patch.status = patch_status

    with pytest.raises(InvalidApprovalStateError):

        approve(d)

    assert d.approval.status == "pending"

    d.db.flush.assert_not_called()


# ==========================================
# Reject patches
# ==========================================

def test_reject_approval(dependencies):

    d = dependencies

    result = reject(d)

    assert result.status == "rejected"

    assert d.approval.status == "rejected"

    assert d.patch.status == "rejected"

    assert result.review_comment == (
        "Changes rejected."
    )

    assert result.reviewed_at is not None

    d.db.flush.assert_called_once()

    d.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "approval_status",
    [
        "approved",
        "rejected",
        "applying",
        "applied",
        "failed",
        "stale",
    ],
)
def test_only_pending_approval_can_be_rejected(
    dependencies,
    approval_status,
):

    d = dependencies

    d.approval.status = approval_status

    with pytest.raises(InvalidApprovalStateError):

        reject(d)

    assert d.patch.status == "proposed"

    d.db.flush.assert_not_called()


def test_reject_unavailable_patch(dependencies):

    d = dependencies

    d.patch.status = "applied"

    with pytest.raises(InvalidApprovalStateError):

        reject(d)

    assert d.approval.status == "pending"


# ==========================================
# Patch locking validation
# ==========================================

def test_lock_empty_patch_set(dependencies):

    d = dependencies

    with pytest.raises(ApprovalVerificationError):

        d.service._lock_patches(
            d.db,
            task_id=d.task.id,
            patch_ids=[],
        )

    d.db.scalars.assert_not_called()


def test_lock_duplicate_patch_ids(dependencies):

    d = dependencies

    with pytest.raises(ApprovalVerificationError):

        d.service._lock_patches(
            d.db,
            task_id=d.task.id,
            patch_ids=[
                d.patch.id,
                d.patch.id,
            ],
        )

    d.db.scalars.assert_not_called()


def test_lock_missing_patch(dependencies):

    d = dependencies

    d.db.scalars.return_value.all.return_value = []

    with pytest.raises(ApprovalVerificationError):

        d.service._lock_patches(
            d.db,
            task_id=d.task.id,
            patch_ids=[d.patch.id],
        )


def test_lock_valid_patch_set(dependencies):

    d = dependencies

    result = d.service._lock_patches(
        d.db,
        task_id=d.task.id,
        patch_ids=[d.patch.id],
    )

    assert result == [d.patch]


from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import app.models

from app.models.user import Usermodel
from app.models.repository import Repository
from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep
from app.models.agent_patch import AgentPatch
from app.models.agent_execution import AgentExecution
from app.models.agent_approval import AgentApproval

from app.schemas.agent_approval import (
    ApprovalCreateRequest,
    ApprovalReviewRequest,
    ApprovalRejectRequest,
)

from app.schemas.agent_patch import (
    PatchReviewMetadata,
    PatchStatistics,
    FileValidationResult,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
)

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)

from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    DuplicateApprovalError,
    InvalidApprovalStateError,
    ApprovalVerificationError,
)


COMMIT_SHA = "a" * 40
FILE_PATH = "app/example.py"


# ==========================================
# Database fixtures
# ==========================================

@pytest.fixture
def user_factory(db_session):

    def create_user():

        unique_id = uuid4().hex

        user = Usermodel(
            github_id=(
                uuid4().int % 2_000_000_000
            ) + 1,
            github_login=f"user_{unique_id}",
            email=f"{unique_id}@example.com",
        )

        db_session.add(user)
        db_session.flush()

        return user

    return create_user


@pytest.fixture
def dependencies(
    db_session,
    user_factory,
):

    owner = user_factory()
    other_user = user_factory()

    unique_id = uuid4().hex

    repository = Repository(
        user_id=owner.id,
        github_repo_id=(
            uuid4().int % (2**63 - 1)
        ),
        owner=owner.github_login,
        name=f"repo_{unique_id}",
        full_name=(
            f"{owner.github_login}/repo_{unique_id}"
        ),
        default_branch="main",
        private=True,
        html_url=(
            f"https://github.com/"
            f"{owner.github_login}/repo_{unique_id}"
        ),
    )

    db_session.add(repository)
    db_session.flush()

    conversation = (
        ConversationService().create_conversation(
            db_session,
            user_id=owner.id,
            repository_id=repository.id,
        )
    )

    task = AgentTask(
        user_id=owner.id,
        repository_id=repository.id,
        conversation_id=conversation.id,
        title="Create example file",
        prompt="Create a Python example file",
        status="completed",
        plan_data={
            "indexed_commit_sha": COMMIT_SHA,
        },
    )

    db_session.add(task)
    db_session.flush()

    step = AgentStep(
        task_id=task.id,
        step_number=1,
        step_type="generate_patch",
        status="completed",
        input_data={
            "tool_arguments": {
                "instruction": "Create example file",
                "target_files": [FILE_PATH],
            }
        },
    )

    db_session.add(step)
    db_session.flush()

    metadata = PatchReviewMetadata(
        summary="Create example file",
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
    )

    patch = AgentPatch(
        task_id=task.id,
        step_id=step.id,
        file_path=FILE_PATH,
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
        patch_metadata=metadata.model_dump(
            mode="json"
        ),
    )

    db_session.add(patch)
    db_session.flush()

    stored_patch = (
        PatchPersistenceService().get_patch(
            db_session,
            user_id=owner.id,
            patch_id=patch.id,
        )
    )

    patch_hash = calculate_patch_fingerprint(
        [stored_patch]
    )

    execution = AgentExecution(
        task_id=task.id,
        patch_ids=[str(patch.id)],
        base_commit_sha=COMMIT_SHA,
        patch_hash=patch_hash,
        status="passed",
        exit_code=0,
        stdout="5 passed",
        stderr="",
        duration_seconds=1.5,
        output_truncated=False,
        completed_at=datetime.now(
            timezone.utc
        ),
    )

    db_session.add(execution)
    db_session.flush()

    # Preserve fixtures inside the outer test
    # transaction before testing rollback.
    db_session.commit()

    return SimpleNamespace(
        db=db_session,
        service=ApprovalService(),
        owner_id=owner.id,
        other_user_id=other_user.id,
        repository_id=repository.id,
        task_id=task.id,
        patch_id=patch.id,
        execution_id=execution.id,
        patch_hash=patch_hash,
    )


def create_approval(dependencies):

    return dependencies.service.create_approval(
        dependencies.db,
        user_id=dependencies.owner_id,
        task_id=dependencies.task_id,
        request=ApprovalCreateRequest(
            execution_id=dependencies.execution_id,
        ),
    )


def approve(
    dependencies,
    approval_id,
    *,
    acknowledge_no_tests=False,
    patch_hash=None,
):

    return dependencies.service.approve(
        dependencies.db,
        user_id=dependencies.owner_id,
        approval_id=approval_id,
        request=ApprovalReviewRequest(
            expected_patch_hash=(
                patch_hash
                if patch_hash is not None
                else dependencies.patch_hash
            ),
            review_comment="Reviewed changes",
            acknowledge_no_tests=acknowledge_no_tests,
        ),
    )


def get_patch(dependencies):

    return dependencies.db.get(
        AgentPatch,
        dependencies.patch_id,
        populate_existing=True,
    )


def get_approval(dependencies, approval_id):

    return dependencies.db.get(
        AgentApproval,
        approval_id,
        populate_existing=True,
    )


# ==========================================
# Approval persistence
# ==========================================

def test_create_and_retrieve_approval(
    dependencies,
):

    result = create_approval(dependencies)

    dependencies.db.commit()
    dependencies.db.expire_all()

    record = get_approval(
        dependencies,
        result.id,
    )

    assert record is not None
    assert record.status == "pending"

    assert record.user_id == (
        dependencies.owner_id
    )

    assert record.repository_id == (
        dependencies.repository_id
    )

    assert record.execution_id == (
        dependencies.execution_id
    )

    assert record.patch_ids == [
        str(dependencies.patch_id)
    ]

    assert record.patch_hash == (
        dependencies.patch_hash
    )

    retrieved = dependencies.service.get_approval(
        dependencies.db,
        user_id=dependencies.owner_id,
        approval_id=result.id,
    )

    assert retrieved.id == result.id

    assert get_patch(dependencies).status == (
        "proposed"
    )


def test_duplicate_active_approval(
    dependencies,
):

    create_approval(dependencies)

    with pytest.raises(DuplicateApprovalError):

        create_approval(dependencies)

    records = dependencies.db.scalars(
        select(AgentApproval).where(
            AgentApproval.task_id
            == dependencies.task_id
        )
    ).all()

    assert len(records) == 1


# ==========================================
# Ownership tests
# ==========================================

def test_cross_user_create_rejected(
    dependencies,
):

    with pytest.raises(ApprovalNotFoundError):

        dependencies.service.create_approval(
            dependencies.db,
            user_id=dependencies.other_user_id,
            task_id=dependencies.task_id,
            request=ApprovalCreateRequest(
                execution_id=dependencies.execution_id,
            ),
        )


def test_cross_user_read_rejected(
    dependencies,
):

    approval = create_approval(dependencies)

    with pytest.raises(ApprovalNotFoundError):

        dependencies.service.get_approval(
            dependencies.db,
            user_id=dependencies.other_user_id,
            approval_id=approval.id,
        )


@pytest.mark.parametrize(
    "operation",
    ["approve", "reject"],
)
def test_cross_user_mutation_rejected(
    dependencies,
    operation,
):

    approval = create_approval(dependencies)

    if operation == "approve":

        request = ApprovalReviewRequest(
            expected_patch_hash=dependencies.patch_hash,
        )

    else:

        request = ApprovalRejectRequest()

    method = getattr(
        dependencies.service,
        operation,
    )

    with pytest.raises(ApprovalNotFoundError):

        method(
            dependencies.db,
            user_id=dependencies.other_user_id,
            approval_id=approval.id,
            request=request,
        )

    assert get_approval(
        dependencies,
        approval.id,
    ).status == "pending"

    assert get_patch(dependencies).status == (
        "proposed"
    )


# ==========================================
# Lifecycle tests
# ==========================================

def test_approve_persists_patch_status(
    dependencies,
):

    approval = create_approval(dependencies)

    result = approve(
        dependencies,
        approval.id,
    )

    dependencies.db.commit()
    dependencies.db.expire_all()

    assert result.status == "approved"

    record = get_approval(
        dependencies,
        approval.id,
    )

    assert record.status == "approved"
    assert record.reviewed_at is not None

    assert record.review_comment == (
        "Reviewed changes"
    )

    assert get_patch(dependencies).status == (
        "accepted"
    )


def test_reject_persists_patch_status(
    dependencies,
):

    approval = create_approval(dependencies)

    result = dependencies.service.reject(
        dependencies.db,
        user_id=dependencies.owner_id,
        approval_id=approval.id,
        request=ApprovalRejectRequest(
            review_comment="Rejected changes",
        ),
    )

    dependencies.db.commit()
    dependencies.db.expire_all()

    assert result.status == "rejected"

    record = get_approval(
        dependencies,
        approval.id,
    )

    assert record.status == "rejected"
    assert record.reviewed_at is not None

    assert get_patch(dependencies).status == (
        "rejected"
    )


def test_cannot_approve_twice(
    dependencies,
):

    approval = create_approval(dependencies)

    approve(dependencies, approval.id)

    with pytest.raises(InvalidApprovalStateError):

        approve(dependencies, approval.id)


def test_cannot_approve_rejected_approval(
    dependencies,
):

    approval = create_approval(dependencies)

    dependencies.service.reject(
        dependencies.db,
        user_id=dependencies.owner_id,
        approval_id=approval.id,
        request=ApprovalRejectRequest(),
    )

    with pytest.raises(InvalidApprovalStateError):

        approve(dependencies, approval.id)


# ==========================================
# Verification tests
# ==========================================

def test_incorrect_expected_hash_rejected(
    dependencies,
):

    approval = create_approval(dependencies)

    with pytest.raises(ApprovalVerificationError):

        approve(
            dependencies,
            approval.id,
            patch_hash="f" * 64,
        )

    assert get_approval(
        dependencies,
        approval.id,
    ).status == "pending"

    assert get_patch(dependencies).status == (
        "proposed"
    )


def test_changed_patch_rejected(
    dependencies,
):

    approval = create_approval(dependencies)

    patch = get_patch(dependencies)

    patch.proposed_content = "value = 999\n"

    dependencies.db.flush()

    with pytest.raises(ApprovalVerificationError):

        approve(
            dependencies,
            approval.id,
        )

    assert get_patch(dependencies).status == (
        "proposed"
    )


def test_failed_execution_blocks_approval(
    dependencies,
):

    execution = dependencies.db.get(
        AgentExecution,
        dependencies.execution_id,
    )

    execution.status = "failed"
    execution.exit_code = 1

    dependencies.db.flush()

    with pytest.raises(ApprovalVerificationError):

        create_approval(dependencies)


def test_no_tests_requires_acknowledgement(
    dependencies,
):

    execution = dependencies.db.get(
        AgentExecution,
        dependencies.execution_id,
    )

    execution.status = "error"
    execution.exit_code = 5
    execution.stdout = "no tests ran"
    execution.error_message = None

    dependencies.db.flush()

    approval = create_approval(dependencies)

    with pytest.raises(ApprovalVerificationError):

        approve(
            dependencies,
            approval.id,
            acknowledge_no_tests=False,
        )

    result = approve(
        dependencies,
        approval.id,
        acknowledge_no_tests=True,
    )

    dependencies.db.commit()

    assert result.status == "approved"

    assert result.acknowledge_no_tests is True

    assert get_approval(
        dependencies,
        approval.id,
    ).acknowledge_no_tests is True


# ==========================================
# Transaction tests
# ==========================================

def test_create_approval_rollback(
    dependencies,
):

    approval = create_approval(dependencies)

    approval_id = approval.id

    dependencies.db.rollback()

    assert get_approval(
        dependencies,
        approval_id,
    ) is None

    assert get_patch(dependencies).status == (
        "proposed"
    )


def test_approve_rollback_restores_status(
    dependencies,
):

    approval = create_approval(dependencies)

    approval_id = approval.id

    dependencies.db.commit()

    approve(
        dependencies,
        approval_id,
    )

    assert get_patch(dependencies).status == (
        "accepted"
    )

    dependencies.db.rollback()

    assert get_approval(
        dependencies,
        approval_id,
    ).status == "pending"

    assert get_patch(dependencies).status == (
        "proposed"
    )


def test_database_rejects_invalid_approval_status(
    dependencies,
):

    approval = create_approval(dependencies)

    dependencies.db.commit()

    record = get_approval(
        dependencies,
        approval.id,
    )

    with pytest.raises(IntegrityError):

        with dependencies.db.begin_nested():

            record.status = "invalid-status"

            dependencies.db.flush()

    assert get_approval(
        dependencies,
        approval.id,
    ).status == "pending"

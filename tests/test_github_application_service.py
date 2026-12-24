
import hashlib

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    ApprovalVerificationError,
    InvalidApprovalStateError,
)

from app.services.agent.execution_service import (
    ExecutionService,
)

from app.services.agent.workspace_service import (
    WorkspaceService,
)

from app.services.agent.patch_application_service import (
    PatchApplicationService,
)

from app.services.agent.github_application_service import (
    GitHubApplicationService,
    GitHubApplicationPermissionError,
    GitHubApplicationRevisionError,
    GitHubApplicationConflictError,
    GitHubApplicationUncertainError,
)

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)

from app.services.github.client import (
    GitHubClient,
    GitHubAPIError,
)


USER_ID = 1
REPOSITORY_ID = 2
GITHUB_REPO_ID = 12345

OWNER = "test-owner"
REPOSITORY = "test-repository"

BASE_COMMIT_SHA = "a" * 40
BASE_TREE_SHA = "b" * 40
TREE_SHA = "c" * 40
COMMIT_SHA = "d" * 40


# ==========================================
# Helpers
# ==========================================

def git_blob_sha(content):

    raw = content.encode("utf-8")

    return hashlib.sha1(
        f"blob {len(raw)}\0".encode("ascii")
        + raw
    ).hexdigest()


def sha256(content):

    return hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()


# ==========================================
# Fixtures
# ==========================================

@pytest.fixture
def dependencies():

    db = MagicMock()

    task_id = uuid4()
    approval_id = uuid4()
    execution_id = uuid4()

    original_content = "value = 1\n"
    proposed_content = "value = 2\n"

    patch = SimpleNamespace(
        id=uuid4(),
        task_id=task_id,
        step_id=uuid4(),
        file_path="app/main.py",
        operation="modify",
        status="accepted",
        base_commit_sha=BASE_COMMIT_SHA,
        original_content=original_content,
        proposed_content=proposed_content,
        original_content_hash=sha256(
            original_content
        ),
        original_blob_sha=git_blob_sha(
            original_content
        ),
        diff=(
            "--- a/app/main.py\n"
            "+++ b/app/main.py\n"
            "@@ -1 +1 @@\n"
            "-value = 1\n"
            "+value = 2\n"
        ),
    )

    patch_hash = calculate_patch_fingerprint(
        [patch]
    )

    approval = SimpleNamespace(
        id=approval_id,
        task_id=task_id,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        execution_id=execution_id,
        patch_ids=[str(patch.id)],
        patch_hash=patch_hash,
        base_commit_sha=BASE_COMMIT_SHA,
        status="approved",
        acknowledge_no_tests=False,
        branch_name=None,
        commit_sha=None,
        error_message=None,
        applied_at=None,
    )

    context = SimpleNamespace(
        task_id=task_id,
        user_id=USER_ID,
        repository_id=REPOSITORY_ID,
        github_repo_id=GITHUB_REPO_ID,
        owner=OWNER,
        repository_name=REPOSITORY,
        base_commit_sha=BASE_COMMIT_SHA,
        patches=(patch,),
    )

    preview = SimpleNamespace(
        patches=[patch],
        patch_hash=patch_hash,
        base_commit_sha=BASE_COMMIT_SHA,
        can_approve=True,
        requires_no_tests_acknowledgement=False,
        blocking_reasons=[],
    )

    approval_service = MagicMock(
        spec=ApprovalService
    )

    approval_service._lock_approval.return_value = (
        approval
    )

    approval_service._lock_patches.return_value = [
        patch
    ]

    approval_service.patch_review_service = (
        MagicMock()
    )

    approval_service.patch_review_service \
        .build_preview.return_value = preview

    execution_service = MagicMock(
        spec=ExecutionService
    )

    execution_service.prepare.return_value = (
        context
    )

    workspace_service = MagicMock(
        spec=WorkspaceService
    )

    workspace_service.file_context = MagicMock()

    workspace_service.file_context \
        ._repository_path.return_value = (
            f"/repos/{OWNER}/{REPOSITORY}"
        )

    original_entry = {
        "path": patch.file_path,
        "type": "blob",
        "mode": "100644",
        "sha": patch.original_blob_sha,
        "size": len(
            original_content.encode("utf-8")
        ),
    }

    workspace_service._get_entries = AsyncMock(
        return_value=[original_entry]
    )

    workspace_service._validate_entries.return_value = (
        [original_entry],
        [],
    )

    workspace = MagicMock()

    @asynccontextmanager
    async def create_workspace(
        *args,
        **kwargs,
    ):

        yield workspace

    workspace_service.create.side_effect = (
        create_workspace
    )

    patch_application_service = MagicMock(
        spec=PatchApplicationService
    )

    client = MagicMock(
        spec=GitHubClient
    )

    client.get_repository.return_value = {
        "id": GITHUB_REPO_ID,
        "default_branch": "main",
        "permissions": {
            "push": True,
        },
        "archived": False,
        "disabled": False,
    }

    branch_name = (
        f"ai-agent/{approval_id.hex}"
    )

    async def get_branch_head(
        *,
        owner,
        repository,
        branch_name,
    ):

        if branch_name == "main":

            return BASE_COMMIT_SHA

        raise GitHubAPIError(
            status_code=404,
            message="Not Found",
        )

    client.get_branch_head.side_effect = (
        get_branch_head
    )

    client.get_git_commit.return_value = {
        "sha": BASE_COMMIT_SHA,
        "tree": {
            "sha": BASE_TREE_SHA,
        },
    }

    client._extract_git_sha.side_effect = (
        GitHubClient._extract_git_sha
    )

    async def create_blob(
        *,
        owner,
        repository,
        content,
    ):

        return git_blob_sha(content)

    client.create_git_blob.side_effect = (
        create_blob
    )

    client.create_git_tree.return_value = (
        TREE_SHA
    )

    client.create_git_commit.return_value = (
        COMMIT_SHA
    )

    client.create_agent_branch.return_value = (
        COMMIT_SHA
    )

    service = GitHubApplicationService(
        approval_service=approval_service,
        execution_service=execution_service,
        workspace_service=workspace_service,
        patch_application_service=(
            patch_application_service
        ),
    )

    return SimpleNamespace(
        db=db,
        approval=approval,
        patch=patch,
        context=context,
        preview=preview,
        original_entry=original_entry,
        approval_service=approval_service,
        execution_service=execution_service,
        workspace_service=workspace_service,
        patch_application_service=(
            patch_application_service
        ),
        workspace=workspace,
        client=client,
        service=service,
        branch_name=branch_name,
    )


# ==========================================
# Application helpers
# ==========================================

async def apply(d):

    return await d.service.apply(
        d.db,
        user_id=USER_ID,
        approval_id=d.approval.id,
        github_client=d.client,
    )


async def reconcile(d):

    return await d.service.reconcile(
        d.db,
        user_id=USER_ID,
        approval_id=d.approval.id,
        github_client=d.client,
    )


def assert_no_github_writes(d):

    d.client.create_git_blob.assert_not_awaited()

    d.client.create_git_tree.assert_not_awaited()

    d.client.create_git_commit.assert_not_awaited()

    d.client.create_agent_branch.assert_not_awaited()


# ==========================================
# Successful application
# ==========================================

@pytest.mark.asyncio
async def test_apply_approved_patches(dependencies):

    d = dependencies

    result = await apply(d)

    assert result.status == "applied"

    assert result.approval_id == d.approval.id

    assert result.commit_sha == COMMIT_SHA

    assert result.branch_name == d.branch_name

    assert d.approval.status == "applied"

    assert d.patch.status == "applied"

    assert d.approval.applied_at is not None

    assert d.approval.error_message is None

    d.patch_application_service.apply \
        .assert_called_once_with(
            workspace=d.workspace,
            context=d.context,
        )

    d.client.create_git_blob \
        .assert_awaited_once_with(
            owner=OWNER,
            repository=REPOSITORY,
            content=d.patch.proposed_content,
        )

    d.client.create_git_commit \
        .assert_awaited_once_with(
            owner=OWNER,
            repository=REPOSITORY,
            message=(
                "Apply approved AI agent patches\n\n"
                f"Approval: {d.approval.id}"
            ),
            tree_sha=TREE_SHA,
            parent_sha=BASE_COMMIT_SHA,
        )

    d.client.create_agent_branch \
        .assert_awaited_once_with(
            owner=OWNER,
            repository=REPOSITORY,
            branch_name=d.branch_name,
            commit_sha=COMMIT_SHA,
        )

    assert d.db.commit.call_count == 3


@pytest.mark.asyncio
async def test_commit_persisted_before_publication(
    dependencies,
):

    d = dependencies

    async def publish(**kwargs):

        assert d.approval.status == "applying"

        assert d.approval.commit_sha == COMMIT_SHA

        assert d.approval.branch_name == (
            d.branch_name
        )

        assert d.db.commit.call_count >= 2

        return COMMIT_SHA

    d.client.create_agent_branch.side_effect = (
        publish
    )

    result = await apply(d)

    assert result.status == "applied"


@pytest.mark.asyncio
async def test_preserve_executable_file_mode(
    dependencies,
):

    d = dependencies

    d.original_entry["mode"] = "100755"

    await apply(d)

    entries = (
        d.client.create_git_tree
        .await_args.kwargs["entries"]
    )

    assert entries[0]["mode"] == "100755"

    assert entries[0]["path"] == (
        d.patch.file_path
    )


@pytest.mark.asyncio
async def test_create_new_file(dependencies):

    d = dependencies

    d.patch.operation = "create"

    d.patch.original_content = None

    d.patch.original_content_hash = None

    d.patch.original_blob_sha = None

    d.patch.diff = (
        "--- /dev/null\n"
        "+++ b/app/main.py\n"
        "@@ -0,0 +1 @@\n"
        "+value = 2\n"
    )

    patch_hash = calculate_patch_fingerprint(
        [d.patch]
    )

    d.approval.patch_hash = patch_hash

    d.preview.patch_hash = patch_hash

    d.workspace_service._get_entries.return_value = []

    d.workspace_service._validate_entries \
        .return_value = ([], [])

    result = await apply(d)

    assert result.status == "applied"

    entries = (
        d.client.create_git_tree
        .await_args.kwargs["entries"]
    )

    assert entries[0]["mode"] == "100644"


@pytest.mark.asyncio
async def test_apply_multiple_files_single_commit(
    dependencies,
):

    d = dependencies

    second_patch = SimpleNamespace(
        **vars(d.patch)
    )

    second_patch.id = uuid4()

    second_patch.file_path = "app/utils.py"

    second_patch.operation = "create"

    second_patch.original_content = None

    second_patch.original_content_hash = None

    second_patch.original_blob_sha = None

    second_patch.proposed_content = (
        "def add(a, b):\n"
        "    return a + b\n"
    )

    second_patch.diff = (
        "--- /dev/null\n"
        "+++ b/app/utils.py\n"
        "@@ -0,0 +1,2 @@\n"
        "+def add(a, b):\n"
        "+    return a + b\n"
    )

    patches = [
        d.patch,
        second_patch,
    ]

    d.context.patches = tuple(patches)

    d.preview.patches = patches

    d.approval.patch_ids = [
        str(patch.id)
        for patch in patches
    ]

    patch_hash = calculate_patch_fingerprint(
        patches
    )

    d.approval.patch_hash = patch_hash

    d.preview.patch_hash = patch_hash

    d.approval_service._lock_patches \
        .return_value = patches

    result = await apply(d)

    assert result.status == "applied"

    assert d.patch.status == "applied"

    assert second_patch.status == "applied"

    assert (
        d.client.create_git_blob.await_count
        == 2
    )

    d.client.create_git_tree \
        .assert_awaited_once()

    d.client.create_git_commit \
        .assert_awaited_once()

    d.client.create_agent_branch \
        .assert_awaited_once()

    entries = (
        d.client.create_git_tree
        .await_args.kwargs["entries"]
    )

    assert {
        entry["path"]
        for entry in entries
    } == {
        "app/main.py",
        "app/utils.py",
    }


# ==========================================
# Approval state validation
# ==========================================

@pytest.mark.asyncio
@pytest.mark.parametrize(
    "approval_status",
    [
        "pending",
        "rejected",
        "applying",
        "failed",
        "stale",
    ],
)
async def test_only_approved_can_be_applied(
    dependencies,
    approval_status,
):

    d = dependencies

    d.approval.status = approval_status

    with pytest.raises(InvalidApprovalStateError):

        await apply(d)

    assert_no_github_writes(d)

    d.db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_already_applied_is_idempotent(
    dependencies,
):

    d = dependencies

    d.approval.status = "applied"

    d.approval.commit_sha = COMMIT_SHA

    d.approval.branch_name = d.branch_name

    d.approval.applied_at = datetime.now(
        timezone.utc
    )

    result = await apply(d)

    assert result.status == "applied"

    assert result.commit_sha == COMMIT_SHA

    assert_no_github_writes(d)

    d.client.get_repository.assert_not_awaited()


@pytest.mark.asyncio
async def test_approval_not_found(dependencies):

    d = dependencies

    d.approval_service._lock_approval.side_effect = (
        ApprovalNotFoundError(
            "Approval not found."
        )
    )

    with pytest.raises(ApprovalNotFoundError):

        await apply(d)

    assert_no_github_writes(d)


# ==========================================
# Patch verification
# ==========================================

@pytest.mark.asyncio
async def test_changed_approved_fingerprint(
    dependencies,
):

    d = dependencies

    d.preview.patch_hash = "f" * 64

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)

    assert d.approval.status == "approved"


@pytest.mark.asyncio
async def test_changed_execution_context(
    dependencies,
):

    d = dependencies

    d.patch.proposed_content = (
        "value = 999\n"
    )

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_blocked_execution(dependencies):

    d = dependencies

    d.preview.can_approve = False

    d.preview.blocking_reasons = [
        "Execution failed."
    ]

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_missing_no_tests_acknowledgement(
    dependencies,
):

    d = dependencies

    d.preview.requires_no_tests_acknowledgement = (
        True
    )

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_apply_acknowledged_no_tests(
    dependencies,
):

    d = dependencies

    d.preview.requires_no_tests_acknowledgement = (
        True
    )

    d.approval.acknowledge_no_tests = True

    result = await apply(d)

    assert result.status == "applied"


@pytest.mark.asyncio
async def test_context_repository_mismatch(
    dependencies,
):

    d = dependencies

    d.context.repository_id = 999

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_context_revision_mismatch(
    dependencies,
):

    d = dependencies

    d.context.base_commit_sha = "f" * 40

    with pytest.raises(ApprovalVerificationError):

        await apply(d)

    assert_no_github_writes(d)


# ==========================================
# GitHub repository validation
# ==========================================

@pytest.mark.asyncio
async def test_repository_identity_mismatch(
    dependencies,
):

    d = dependencies

    d.client.get_repository.return_value["id"] = (
        999
    )

    with pytest.raises(
        GitHubApplicationConflictError
    ):

        await apply(d)

    assert d.approval.status == "failed"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_repository_write_permission_denied(
    dependencies,
):

    d = dependencies

    d.client.get_repository.return_value[
        "permissions"
    ] = {
        "push": False,
    }

    with pytest.raises(
        GitHubApplicationPermissionError
    ):

        await apply(d)

    assert d.approval.status == "failed"

    assert_no_github_writes(d)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "field",
    ["archived", "disabled"],
)
async def test_repository_unavailable(
    dependencies,
    field,
):

    d = dependencies

    d.client.get_repository.return_value[field] = (
        True
    )

    with pytest.raises(
        GitHubApplicationPermissionError
    ):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_stale_repository_revision(
    dependencies,
):

    d = dependencies

    d.client.get_branch_head.side_effect = None

    d.client.get_branch_head.return_value = (
        "f" * 40
    )

    with pytest.raises(
        GitHubApplicationRevisionError
    ):

        await apply(d)

    assert d.approval.status == "stale"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_default_branch_protection(
    dependencies,
):

    d = dependencies

    d.client.get_repository.return_value[
        "default_branch"
    ] = d.branch_name

    with pytest.raises(
        GitHubApplicationConflictError
    ):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_existing_agent_branch(
    dependencies,
):

    d = dependencies

    d.client.get_branch_head.side_effect = [
        BASE_COMMIT_SHA,
        COMMIT_SHA,
    ]

    with pytest.raises(
        GitHubApplicationConflictError
    ):

        await apply(d)

    assert_no_github_writes(d)


# ==========================================
# Git object validation
# ==========================================

@pytest.mark.asyncio
async def test_original_blob_mismatch(
    dependencies,
):

    d = dependencies

    d.original_entry["sha"] = "f" * 40

    with pytest.raises(
        GitHubApplicationConflictError
    ):

        await apply(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_created_blob_integrity_mismatch(
    dependencies,
):

    d = dependencies

    d.client.create_git_blob.side_effect = None

    d.client.create_git_blob.return_value = (
        "f" * 40
    )

    with pytest.raises(
        GitHubApplicationConflictError
    ):

        await apply(d)

    assert d.approval.status == "failed"

    d.client.create_git_tree.assert_not_awaited()

    d.client.create_git_commit.assert_not_awaited()

    d.client.create_agent_branch.assert_not_awaited()


@pytest.mark.asyncio
async def test_local_patch_application_failure(
    dependencies,
):

    d = dependencies

    d.patch_application_service.apply.side_effect = (
        RuntimeError(
            "Local patch validation failed."
        )
    )

    with pytest.raises(RuntimeError):

        await apply(d)

    assert d.approval.status == "failed"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_git_commit_creation_failure(
    dependencies,
):

    d = dependencies

    d.client.create_git_commit.side_effect = (
        GitHubAPIError(
            status_code=403,
            message="Permission denied.",
        )
    )

    with pytest.raises(GitHubAPIError):

        await apply(d)

    assert d.approval.status == "failed"

    d.client.create_agent_branch.assert_not_awaited()


@pytest.mark.asyncio
async def test_revision_changes_before_publication(
    dependencies,
):

    d = dependencies

    d.client.get_branch_head.side_effect = [
        BASE_COMMIT_SHA,
        GitHubAPIError(404, "Not Found"),
        "f" * 40,
    ]

    with pytest.raises(
        GitHubApplicationRevisionError
    ):

        await apply(d)

    assert d.approval.status == "stale"

    d.client.create_agent_branch.assert_not_awaited()


# ==========================================
# Uncertain publication
# ==========================================

@pytest.mark.asyncio
async def test_branch_created_despite_network_error(
    dependencies,
):

    d = dependencies

    d.client.create_agent_branch.side_effect = (
        GitHubAPIError(
            status_code=0,
            message="Unknown write outcome.",
        )
    )

    d.client.get_branch_head.side_effect = [
        BASE_COMMIT_SHA,
        GitHubAPIError(404, "Not Found"),
        BASE_COMMIT_SHA,
        COMMIT_SHA,
    ]

    result = await apply(d)

    assert result.status == "applied"

    assert d.patch.status == "applied"

    d.client.create_agent_branch \
        .assert_awaited_once()


@pytest.mark.asyncio
async def test_uncertain_branch_publication(
    dependencies,
):

    d = dependencies

    d.client.create_agent_branch.side_effect = (
        GitHubAPIError(
            status_code=0,
            message="Unknown write outcome.",
        )
    )

    with pytest.raises(
        GitHubApplicationUncertainError
    ):

        await apply(d)

    assert d.approval.status == "applying"

    assert d.approval.commit_sha == COMMIT_SHA

    assert d.approval.branch_name == d.branch_name

    assert d.approval.error_message is not None

    assert d.patch.status == "accepted"

    d.client.create_agent_branch \
        .assert_awaited_once()


# ==========================================
# Reconciliation
# ==========================================

@pytest.mark.asyncio
async def test_reconcile_success(dependencies):

    d = dependencies

    d.approval.status = "applying"

    d.approval.commit_sha = COMMIT_SHA

    d.approval.branch_name = d.branch_name

    d.client.get_branch_head.side_effect = None

    d.client.get_branch_head.return_value = (
        COMMIT_SHA
    )

    result = await reconcile(d)

    assert result.status == "applied"

    assert d.approval.status == "applied"

    assert d.patch.status == "applied"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_reconcile_missing_branch(
    dependencies,
):

    d = dependencies

    d.approval.status = "applying"

    d.approval.commit_sha = COMMIT_SHA

    d.approval.branch_name = d.branch_name

    with pytest.raises(
        GitHubApplicationUncertainError
    ):

        await reconcile(d)

    assert d.approval.status == "applying"

    assert d.patch.status == "accepted"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_reconcile_wrong_commit(
    dependencies,
):

    d = dependencies

    d.approval.status = "applying"

    d.approval.commit_sha = COMMIT_SHA

    d.approval.branch_name = d.branch_name

    d.client.get_branch_head.side_effect = None

    d.client.get_branch_head.return_value = (
        "f" * 40
    )

    with pytest.raises(
        GitHubApplicationUncertainError
    ):

        await reconcile(d)

    assert d.approval.status == "applying"

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_reconcile_invalid_state(
    dependencies,
):

    d = dependencies

    with pytest.raises(InvalidApprovalStateError):

        await reconcile(d)

    assert_no_github_writes(d)


@pytest.mark.asyncio
async def test_reconcile_missing_commit_sha(
    dependencies,
):

    d = dependencies

    d.approval.status = "applying"

    d.approval.branch_name = d.branch_name

    d.approval.commit_sha = None

    with pytest.raises(InvalidApprovalStateError):

        await reconcile(d)

    assert_no_github_writes(d)

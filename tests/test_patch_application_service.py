
import hashlib

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.schemas.agent_execution import WorkspaceInfo

from app.services.agent.workspace_service import (
    ExecutionWorkspace,
)

from app.services.agent.patch_application_service import (
    PatchApplicationService,
    PatchApplicationConflictError,
    PatchApplicationSecurityError,
)


BASE_SHA = "a" * 40


@pytest.fixture
def workspace(tmp_path):

    return ExecutionWorkspace(
        root=tmp_path,
        info=WorkspaceInfo(
            execution_id=uuid4(),
            repository_id=1,
            base_commit_sha=BASE_SHA,
            files_count=0,
            total_bytes=0,
        ),
    )


def make_patch(
    *,
    task_id,
    path="calculator.py",
    operation="modify",
    original="def add(a, b):\n    return a - b\n",
    proposed="def add(a, b):\n    return a + b\n",
):

    content_hash = None
    blob_sha = None

    if original is not None:

        raw = original.encode("utf-8")

        content_hash = hashlib.sha256(
            raw
        ).hexdigest()

        blob_sha = hashlib.sha1(
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        ).hexdigest()

    return SimpleNamespace(
        task_id=task_id,
        file_path=path,
        operation=operation,
        status="proposed",
        base_commit_sha=BASE_SHA,
        original_content=original,
        proposed_content=proposed,
        original_content_hash=content_hash,
        original_blob_sha=blob_sha,
    )


def make_context(task_id, patches):

    return SimpleNamespace(
        task_id=task_id,
        repository_id=1,
        base_commit_sha=BASE_SHA,
        patches=tuple(patches),
    )


def test_modify_existing_file(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
    )

    destination = (
        workspace.root / patch.file_path
    )

    destination.write_bytes(
        patch.original_content.encode("utf-8")
    )

    result = PatchApplicationService().apply(
        workspace=workspace,
        context=make_context(task_id, [patch]),
    )

    assert destination.read_bytes() == (
        patch.proposed_content.encode("utf-8")
    )

    assert result.modified_count == 1
    assert result.created_count == 0


def test_create_new_file(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
        path="app/helper.py",
        operation="create",
        original=None,
        proposed="def hello():\n    return 'hello'\n",
    )

    result = PatchApplicationService().apply(
        workspace=workspace,
        context=make_context(task_id, [patch]),
    )

    destination = (
        workspace.root / patch.file_path
    )

    assert destination.exists()
    assert result.created_count == 1
    assert result.modified_count == 0


def test_original_content_conflict(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
    )

    destination = (
        workspace.root / patch.file_path
    )

    destination.write_bytes(
        b"unexpected content\n"
    )

    with pytest.raises(
        PatchApplicationConflictError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=make_context(task_id, [patch]),
        )


def test_create_existing_file_rejected(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
        operation="create",
        original=None,
    )

    destination = (
        workspace.root / patch.file_path
    )

    destination.write_bytes(
        b"existing file\n"
    )

    with pytest.raises(
        PatchApplicationConflictError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=make_context(task_id, [patch]),
        )


def test_revision_mismatch(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
    )

    context = make_context(
        task_id,
        [patch],
    )

    context.base_commit_sha = "b" * 40

    with pytest.raises(
        PatchApplicationConflictError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=context,
        )


def test_duplicate_target_rejected(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
        operation="create",
        original=None,
    )

    with pytest.raises(
        PatchApplicationSecurityError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=make_context(
                task_id,
                [patch, patch],
            ),
        )


def test_invalid_hash_rejected(workspace):

    task_id = uuid4()

    patch = make_patch(
        task_id=task_id,
    )

    patch.original_content_hash = "0" * 64

    destination = (
        workspace.root / patch.file_path
    )

    destination.write_bytes(
        patch.original_content.encode("utf-8")
    )

    with pytest.raises(
        PatchApplicationConflictError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=make_context(task_id, [patch]),
        )


def test_validate_all_before_writing(workspace):

    task_id = uuid4()

    first = make_patch(
        task_id=task_id,
        path="first.py",
        operation="create",
        original=None,
    )

    second = make_patch(
        task_id=task_id,
        path="missing.py",
        operation="modify",
    )

    with pytest.raises(
        PatchApplicationConflictError
    ):

        PatchApplicationService().apply(
            workspace=workspace,
            context=make_context(
                task_id,
                [first, second],
            ),
        )

    assert not (
        workspace.root / "first.py"
    ).exists()

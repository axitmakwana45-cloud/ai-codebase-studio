
import base64
import hashlib

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.services.agent.workspace_service import (
    WorkspaceService,
    WorkspaceSecurityError,
    WorkspaceSnapshotError,
    WorkspaceLimitError,
)


def test_valid_workspace_path():

    assert WorkspaceService._validate_path(
        "app/services/auth.py"
    ) == "app/services/auth.py"


@pytest.mark.parametrize(
    "path",
    [
        "../secret.py",
        "/etc/passwd",
        "C:/Windows/test.py",
        "app/../../secret.py",
        "app\\secret.py",
        ".git/config",
        "app/CON.py",
        "app/file.py.",
        "app//file.py",
    ],
)
def test_unsafe_workspace_paths(path):

    with pytest.raises(WorkspaceSecurityError):

        WorkspaceService._validate_path(path)


def test_symlink_rejected():

    service = WorkspaceService()

    with pytest.raises(WorkspaceSecurityError):

        service._validate_entries([
            {
                "path": "link.py",
                "type": "blob",
                "mode": "120000",
                "sha": "a" * 40,
                "size": 10,
            }
        ])


def test_case_conflicting_paths():

    service = WorkspaceService()

    with pytest.raises(WorkspaceSecurityError):

        service._validate_entries([
            {
                "path": "main.py",
                "type": "blob",
                "mode": "100644",
                "sha": "a" * 40,
                "size": 10,
            },
            {
                "path": "Main.py",
                "type": "blob",
                "mode": "100644",
                "sha": "b" * 40,
                "size": 10,
            },
        ])


def test_workspace_file_size_limit():

    service = WorkspaceService()

    with pytest.raises(WorkspaceLimitError):

        service._validate_entries([
            {
                "path": "large.py",
                "type": "blob",
                "mode": "100644",
                "sha": "a" * 40,
                "size": (
                    service.settings
                    .AGENT_WORKSPACE_MAX_FILE_BYTES + 1
                ),
            }
        ])


def test_safe_destination(tmp_path):

    destination = WorkspaceService._safe_destination(
        tmp_path,
        "app/main.py",
    )

    assert destination == (
        tmp_path / "app" / "main.py"
    )


def make_workspace_dependencies():

    raw = b"print('hello')\n"

    blob_sha = hashlib.sha1(
        f"blob {len(raw)}\0".encode("ascii")
        + raw
    ).hexdigest()

    service = WorkspaceService()

    service._verify_repository = AsyncMock()

    service._get_entries = AsyncMock(
        return_value=[
            {
                "path": "main.py",
                "type": "blob",
                "mode": "100644",
                "sha": blob_sha,
                "size": len(raw),
            }
        ]
    )

    client = AsyncMock()

    client.get.return_value = {
        "sha": blob_sha,
        "encoding": "base64",
        "content": base64.b64encode(raw).decode(),
    }

    context = SimpleNamespace(
        task_id=uuid4(),
        repository_id=1,
        github_repo_id=100,
        owner="test-owner",
        repository_name="test-repository",
        base_commit_sha="a" * 40,
    )

    return service, client, context, raw


@pytest.mark.asyncio
async def test_workspace_creation_and_cleanup():

    service, client, context, raw = (
        make_workspace_dependencies()
    )

    async with service.create(
        client,
        context=context,
    ) as workspace:

        root = workspace.root

        assert root.exists()

        assert (
            root / "main.py"
        ).read_bytes() == raw

        assert workspace.info.files_count == 1

        assert workspace.info.total_bytes == len(raw)

    assert not root.exists()


@pytest.mark.asyncio
async def test_workspace_cleanup_after_exception():

    service, client, context, _ = (
        make_workspace_dependencies()
    )

    root = None

    with pytest.raises(RuntimeError):

        async with service.create(
            client,
            context=context,
        ) as workspace:

            root = workspace.root

            raise RuntimeError("Execution failed")

    assert root is not None
    assert not root.exists()


@pytest.mark.asyncio
async def test_invalid_blob_integrity():

    service, client, context, raw = (
        make_workspace_dependencies()
    )

    client.get.return_value["content"] = (
        base64.b64encode(
            b"x" * len(raw)
        ).decode()
    )

    with pytest.raises(WorkspaceSnapshotError):

        async with service.create(
            client,
            context=context,
        ):
            pytest.fail(
                "Invalid snapshot must not be returned."
            )

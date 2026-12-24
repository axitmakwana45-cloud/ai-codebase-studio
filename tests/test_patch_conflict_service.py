import hashlib

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    FileSnapshot,
    PreparedFileChange,
    CodeGenerationResult,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
)

from app.services.agent.patch_conflict_service import (
    PatchConflictService,
    PatchRevisionConflictError,
    PatchFileConflictError,
    PatchSyntaxError,
    PatchRepositoryError,
)

COMMIT_SHA = "a" * 40
FILE_PATH = "app/main.py"

@pytest.fixture
def dependencies():

    original = "value = 1\n"

    raw = original.encode("utf-8")

    content_hash = hashlib.sha256(
        raw
    ).hexdigest()

    blob_sha = hashlib.sha1(
        f"blob {len(raw)}\0".encode("ascii")
        + raw
    ).hexdigest()

    change = PreparedFileChange(
        file_path=FILE_PATH,
        operation="modify",
        description="Update value",
        original_content=original,
        proposed_content="value = 2\n",
        original_content_hash=content_hash,
        original_blob_sha=blob_sha,
    )

    result = CodeGenerationResult(
        task_id=uuid4(),
        step_id=uuid4(),
        repository_id=1,
        indexed_commit_sha=COMMIT_SHA,
        summary="Update value",
        changes=[change],
        provider="openai",
        model="test-model",
    )

    patch_set = DiffBuilder().build(
        result
    )

    snapshot = FileSnapshot(
        file_path=FILE_PATH,
        exists=True,
        commit_sha=COMMIT_SHA,
        content=original,
        content_hash=content_hash,
        blob_sha=blob_sha,
    )

    file_service = Mock()

    file_service._repository_path.return_value = (
        "/repos/test-owner/test-repo"
    )

    file_service.retrieve = AsyncMock(
        return_value=(snapshot,)
    )

    client = AsyncMock()

    repository_response = {
        "id": 123,
        "default_branch": "main",
    }

    branch_response = {
        "commit": {
            "sha": COMMIT_SHA,
        },
    }

    client.get.side_effect = [
        repository_response,
        branch_response,
        repository_response,
        branch_response,
    ]

    service = PatchConflictService(
        file_context_service=file_service,
    )

    return SimpleNamespace(
        service=service,
        client=client,
        file_service=file_service,
        patch_set=patch_set,
        snapshot=snapshot,
        result=result,
        repository_response=repository_response,
        branch_response=branch_response,
    )

async def validate(dependencies):

    return await dependencies.service.validate(
        dependencies.client,
        patch_set=dependencies.patch_set,
        allowed_paths=[FILE_PATH],
        owner="test-owner",
        repo="test-repo",
        github_repo_id=123,
    )

@pytest.mark.asyncio
async def test_valid_patch(dependencies):

    result = await validate(dependencies)

    assert result.status == "validated"

    assert (
        result.verified_commit_sha
        == COMMIT_SHA
    )

    assert (
        result.validation_results[0].syntax_status
        == "passed"
    )

    assert (
        result.validation_results[0].conflict_free
        is True
    )

@pytest.mark.asyncio
async def test_revision_conflict(dependencies):

    dependencies.client.get.side_effect = [
        dependencies.repository_response,
        {
            "commit": {
                "sha": "b" * 40,
            },
        },
    ]

    with pytest.raises(PatchRevisionConflictError):

        await validate(dependencies)

    dependencies.file_service.retrieve.assert_not_awaited()

@pytest.mark.asyncio
async def test_repository_identity_mismatch(
    dependencies,
):

    dependencies.client.get.side_effect = [
        {
            "id": 999,
            "default_branch": "main",
        },
    ]

    with pytest.raises(PatchRepositoryError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_original_file_missing(dependencies):

    dependencies.file_service.retrieve.return_value = (
        FileSnapshot(
            file_path=FILE_PATH,
            exists=False,
            commit_sha=COMMIT_SHA,
        ),
    )

    with pytest.raises(PatchFileConflictError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_original_content_changed(
    dependencies,
):

    snapshot = dependencies.snapshot.model_copy(
        update={
            "content": "value = 100\n",
        }
    )

    dependencies.file_service.retrieve.return_value = (
        snapshot,
    )

    with pytest.raises(PatchFileConflictError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_revision_changed_during_validation(
    dependencies,
):

    dependencies.client.get.side_effect = [
        dependencies.repository_response,
        dependencies.branch_response,
        dependencies.repository_response,
        {
            "commit": {
                "sha": "b" * 40,
            },
        },
    ]

    with pytest.raises(PatchRevisionConflictError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_default_branch_changed(dependencies):

    dependencies.client.get.side_effect = [
        dependencies.repository_response,
        dependencies.branch_response,
        {
            "id": 123,
            "default_branch": "develop",
        },
    ]

    with pytest.raises(PatchRevisionConflictError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_create_existing_file(dependencies):

    change = PreparedFileChange(
        file_path=FILE_PATH,
        operation="create",
        description="Create source file",
        original_content=None,
        proposed_content="value = 2\n",
        original_content_hash=None,
        original_blob_sha=None,
    )

    result = dependencies.result.model_copy(
        update={
            "changes": [change],
        }
    )

    dependencies.patch_set = (
        DiffBuilder().build(result)
    )

    with pytest.raises(PatchFileConflictError):

        await validate(dependencies)

@pytest.mark.asyncio
async def test_create_new_file(dependencies):

    change = PreparedFileChange(
        file_path=FILE_PATH,
        operation="create",
        description="Create source file",
        original_content=None,
        proposed_content="value = 2\n",
        original_content_hash=None,
        original_blob_sha=None,
    )

    result = dependencies.result.model_copy(
        update={
            "changes": [change],
        }
    )

    dependencies.patch_set = (
        DiffBuilder().build(result)
    )

    dependencies.file_service.retrieve.return_value = (
        FileSnapshot(
            file_path=FILE_PATH,
            exists=False,
            commit_sha=COMMIT_SHA,
        ),
    )

    validated = await validate(dependencies)

    assert validated.status == "validated"

@pytest.mark.asyncio
async def test_invalid_generated_python(
    dependencies,
):

    change = dependencies.result.changes[0].model_copy(
        update={
            "proposed_content": "def broken(:\n",
        }
    )

    result = dependencies.result.model_copy(
        update={
            "changes": [change],
        }
    )

    dependencies.patch_set = (
        DiffBuilder().build(result)
    )

    with pytest.raises(PatchSyntaxError):

        await validate(dependencies)

@pytest.mark.parametrize(
    "path,content",
    [
        ("main.py", "value = 1\n"),
        ("main.pyi", "value: int\n"),
        ("config.json", '{"enabled": true}'),
        ("config.toml", "enabled = true\n"),
    ],
)
def test_valid_syntax(path, content):

    assert (
        PatchConflictService.validate_syntax(
            path,
            content,
        )
        == "passed"
    )

@pytest.mark.parametrize(
    "path,content",
    [
        ("main.py", "def broken(:"),
        ("config.json", '{"enabled": }'),
        ("config.json", '{"value": NaN}'),
        ("config.toml", "enabled ="),
    ],
)
def test_invalid_syntax(path, content):

    with pytest.raises(PatchSyntaxError):

        PatchConflictService.validate_syntax(
            path,
            content,
        )

def test_unsupported_syntax_validation():

    result = PatchConflictService.validate_syntax(
        "main.js",
        "const value = 1;",
    )

    assert result == "not_checked"
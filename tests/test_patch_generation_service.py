from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
)

from app.services.agent.patch_generation_service import (
    PatchGenerationService,
)

from app.services.agent.patch_persistence_service import (
    PatchNotFoundError,
    InvalidPatchStateError,
)

from app.services.agent.patch_conflict_service import (
    PatchRevisionConflictError,
)


@pytest.fixture
def dependencies():

    request = CodeGenerationRequest(
        task_id=uuid4(),
        step_id=uuid4(),
        target_files=["app/main.py"],
    )

    generated = SimpleNamespace(
        task_id=request.task_id,
        step_id=request.step_id,
        repository_id=1,
    )

    patch_set = Mock()

    validated = SimpleNamespace(
        patch_set=patch_set,
    )

    code_service = Mock()

    code_service.generate = AsyncMock(
        return_value=generated
    )

    diff_builder = Mock()

    diff_builder.build.return_value = patch_set

    conflict_service = Mock()

    conflict_service.validate = AsyncMock(
        return_value=validated
    )

    persistence_service = Mock()

    persistence_service.save_patches.return_value = (
        Mock()
    )

    db = Mock()

    db.scalar.return_value = SimpleNamespace(
        id=1,
        owner="test-owner",
        name="test-repo",
        github_repo_id=123,
    )

    github_client = AsyncMock()

    service = PatchGenerationService(
        code_generation_service=code_service,
        diff_builder=diff_builder,
        conflict_service=conflict_service,
        persistence_service=persistence_service,
    )

    return SimpleNamespace(
        service=service,
        db=db,
        request=request,
        github_client=github_client,
        code_service=code_service,
        diff_builder=diff_builder,
        conflict_service=conflict_service,
        persistence_service=persistence_service,
        generated=generated,
        patch_set=patch_set,
        validated=validated,
    )


async def generate(dependencies):

    return await dependencies.service.generate(
        dependencies.db,
        user_id=1,
        request=dependencies.request,
        github_client=dependencies.github_client,
    )


@pytest.mark.asyncio
async def test_generate_and_store_patches(
    dependencies,
):

    result = await generate(dependencies)

    assert result == (
        dependencies.persistence_service
        .save_patches.return_value
    )

    dependencies.code_service.generate.assert_awaited_once()

    dependencies.diff_builder.build.assert_called_once_with(
        dependencies.generated
    )

    dependencies.conflict_service.validate.assert_awaited_once()

    dependencies.persistence_service.save_patches.assert_called_once_with(
        dependencies.db,
        user_id=1,
        validated=dependencies.validated,
        allowed_paths=["app/main.py"],
    )


@pytest.mark.asyncio
async def test_repository_not_found(dependencies):

    dependencies.db.scalar.return_value = None

    with pytest.raises(PatchNotFoundError):

        await generate(dependencies)

    dependencies.persistence_service.save_patches.assert_not_called()


@pytest.mark.asyncio
async def test_conflict_prevents_persistence(
    dependencies,
):

    dependencies.conflict_service.validate.side_effect = (
        PatchRevisionConflictError(
            "Repository changed."
        )
    )

    with pytest.raises(PatchRevisionConflictError):

        await generate(dependencies)

    dependencies.persistence_service.save_patches.assert_not_called()


@pytest.mark.asyncio
async def test_codegen_failure_prevents_persistence(
    dependencies,
):

    dependencies.code_service.generate.side_effect = (
        RuntimeError("Generation failed")
    )

    with pytest.raises(RuntimeError):

        await generate(dependencies)

    dependencies.diff_builder.build.assert_not_called()

    dependencies.persistence_service.save_patches.assert_not_called()


@pytest.mark.asyncio
async def test_task_scope_mismatch(dependencies):

    dependencies.generated.task_id = uuid4()

    with pytest.raises(InvalidPatchStateError):

        await generate(dependencies)

    dependencies.persistence_service.save_patches.assert_not_called()


@pytest.mark.asyncio
async def test_validated_patch_mismatch(dependencies):

    dependencies.validated.patch_set = Mock()

    with pytest.raises(InvalidPatchStateError):

        await generate(dependencies)

    dependencies.persistence_service.save_patches.assert_not_called()


@pytest.mark.asyncio
async def test_service_does_not_commit(dependencies):

    await generate(dependencies)

    dependencies.db.commit.assert_not_called()
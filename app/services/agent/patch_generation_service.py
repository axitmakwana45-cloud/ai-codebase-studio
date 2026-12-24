from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.repository import Repository

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
)

from app.schemas.agent_patch import (
    StoredPatchListResponse,
)

from app.services.agent.code_generation_service import (
    CodeGenerationService,
)

from app.services.agent.diff_builder import (
    DiffBuilder,
)

from app.services.agent.patch_conflict_service import (
    PatchConflictService,
)

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
    PatchNotFoundError,
    InvalidPatchStateError,
)

from app.services.github.client import GitHubClient


class PatchGenerationService:

    def __init__(
        self,
        code_generation_service: CodeGenerationService | None = None,
        diff_builder: DiffBuilder | None = None,
        conflict_service: PatchConflictService | None = None,
        persistence_service: PatchPersistenceService | None = None,
    ):

        self.code_generation_service = (
            code_generation_service
            or CodeGenerationService()
        )

        self.diff_builder = (
            diff_builder or DiffBuilder()
        )

        self.conflict_service = (
            conflict_service or PatchConflictService()
        )

        self.persistence_service = (
            persistence_service
            or PatchPersistenceService()
        )

    async def generate(
        self,
        db: Session,
        *,
        user_id: int,
        request: CodeGenerationRequest,
        github_client: GitHubClient,
    ) -> StoredPatchListResponse:

        # 1. Generate proposed code.

        generated_code = (
            await self.code_generation_service.generate(
                db,
                user_id=user_id,
                request=request,
                github_client=github_client,
            )
        )

        if (
            generated_code.task_id != request.task_id
            or generated_code.step_id != request.step_id
        ):
            raise InvalidPatchStateError(
                "Generated task scope mismatch."
            )

        # 2. Resolve user-owned repository.

        repository = db.scalar(
            select(Repository).where(
                Repository.id
                == generated_code.repository_id,
                Repository.user_id == user_id,
            )
        )

        if repository is None:

            raise PatchNotFoundError(
                "Repository not found."
            )

        # 3. Build deterministic unified diffs.

        patch_set = self.diff_builder.build(
            generated_code
        )

        # 4. Validate security, conflicts and syntax.

        validated = await self.conflict_service.validate(
            github_client,
            patch_set=patch_set,
            allowed_paths=request.target_files,
            owner=repository.owner,
            repo=repository.name,
            github_repo_id=repository.github_repo_id,
        )

        if validated.patch_set != patch_set:

            raise InvalidPatchStateError(
                "Validated patch set mismatch."
            )

        # 5. Persist validated patches.

        return self.persistence_service.save_patches(
            db,
            user_id=user_id,
            validated=validated,
            allowed_paths=request.target_files,
        )


def get_patch_generation_service():

    return PatchGenerationService()
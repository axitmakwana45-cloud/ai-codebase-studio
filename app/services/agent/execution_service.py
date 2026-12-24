
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep
from app.models.repository import Repository

from app.schemas.agent_execution import (
    AgentExecutionRequest,
    ExecutionContext,
)

from app.schemas.agent_patch import (
    GeneratedFilePatch,
    GeneratedPatchSet,
)

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
)

from app.services.agent.patch_validator import (
    PatchValidator,
)


# ==========================================
# Exceptions
# ==========================================

class ExecutionServiceError(Exception):
    """Base execution exception."""


class ExecutionNotFoundError(ExecutionServiceError):
    """Execution resource is unavailable."""


class InvalidExecutionStateError(ExecutionServiceError):
    """Task or patch cannot be executed."""


class ExecutionRevisionError(ExecutionServiceError):
    """Execution revision mismatch."""


# ==========================================
# Execution foundation
# ==========================================

class ExecutionService:

    def __init__(
        self,
        patch_service: PatchPersistenceService | None = None,
        patch_validator: PatchValidator | None = None,
    ):

        self.patch_service = (
            patch_service or PatchPersistenceService()
        )

        self.patch_validator = (
            patch_validator or PatchValidator()
        )

    def prepare(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        request: AgentExecutionRequest,
    ) -> ExecutionContext:

        # 1. Verify task ownership.

        task = db.scalar(
            select(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
            .execution_options(populate_existing=True)
        )

        if task is None:
            raise ExecutionNotFoundError(
                "Agent task not found."
            )

        if task.status not in {
            "queued",
            "running",
            "completed",
        }:
            raise InvalidExecutionStateError(
                "Task is unavailable for execution."
            )

        # 2. Verify repository ownership.

        repository = db.scalar(
            select(Repository).where(
                Repository.id == task.repository_id,
                Repository.user_id == user_id,
            )
        )

        if repository is None:
            raise ExecutionNotFoundError(
                "Repository not found."
            )

        # 3. Retrieve selected patches.

        patches = []

        for patch_id in request.patch_ids:

            patch = self.patch_service.get_patch(
                db,
                user_id=user_id,
                patch_id=patch_id,
            )

            if patch.task_id != task.id:
                raise InvalidExecutionStateError(
                    "Patch belongs to another task."
                )

            if patch.status not in {
                "proposed",
                "accepted",
            }:
                raise InvalidExecutionStateError(
                    "Patch is unavailable for testing."
                )

            if not patch.metadata.validation.conflict_free:
                raise InvalidExecutionStateError(
                    "Patch contains unresolved conflicts."
                )

            if (
                patch.metadata.validation.file_path
                != patch.file_path
            ):
                raise InvalidExecutionStateError(
                    "Patch validation metadata mismatch."
                )

            patches.append(patch)

        # 4. Require a common generation step.

        step_ids = {
            patch.step_id
            for patch in patches
        }

        if len(step_ids) != 1:
            raise InvalidExecutionStateError(
                "Patches must belong to one generation step."
            )

        step_id = next(iter(step_ids))

        step = db.scalar(
            select(AgentStep).where(
                AgentStep.id == step_id,
                AgentStep.task_id == task.id,
            )
        )

        if (
            step is None
            or step.step_type != "generate_patch"
            or step.status in {"failed", "skipped"}
        ):
            raise InvalidExecutionStateError(
                "Invalid patch generation step."
            )

        # 5. Verify common base revision.

        revisions = {
            patch.base_commit_sha
            for patch in patches
        }

        if len(revisions) != 1:
            raise ExecutionRevisionError(
                "Patches use different base revisions."
            )

        base_commit_sha = next(iter(revisions))

        if (
            not isinstance(task.plan_data, dict)
            or task.plan_data.get("indexed_commit_sha")
            != base_commit_sha
        ):
            raise ExecutionRevisionError(
                "Stored plan revision mismatch."
            )

        # 6. Resolve authorized target files.

        if not isinstance(step.input_data, dict):
            raise InvalidExecutionStateError(
                "Invalid stored step input."
            )

        arguments = step.input_data.get(
            "tool_arguments"
        )

        if not isinstance(arguments, dict):
            raise InvalidExecutionStateError(
                "Invalid stored tool arguments."
            )

        allowed_paths = arguments.get("target_files")

        if (
            not isinstance(allowed_paths, list)
            or not allowed_paths
            or not all(
                isinstance(path, str)
                for path in allowed_paths
            )
        ):
            raise InvalidExecutionStateError(
                "Explicit planned target files are required."
            )

        # 7. Reconstruct and validate patch set.

        first = patches[0]

        generated_patches = tuple(
            GeneratedFilePatch(
                file_path=patch.file_path,
                operation=patch.operation,
                description=patch.description,
                original_content=patch.original_content,
                proposed_content=patch.proposed_content,
                original_content_hash=(
                    patch.original_content_hash
                ),
                original_blob_sha=patch.original_blob_sha,
                diff=patch.diff,
                statistics=patch.metadata.statistics,
            )
            for patch in patches
        )

        patch_set = GeneratedPatchSet(
            task_id=task.id,
            step_id=step_id,
            repository_id=repository.id,
            indexed_commit_sha=base_commit_sha,
            summary=first.metadata.summary,
            patches=generated_patches,
            provider=first.metadata.provider,
            model=first.metadata.model,
        )

        self.patch_validator.validate(
            patch_set,
            allowed_paths=allowed_paths,
        )

        # 8. Return validated execution context.

        return ExecutionContext(
            task_id=task.id,
            user_id=user_id,
            repository_id=repository.id,
            github_repo_id=repository.github_repo_id,
            owner=repository.owner,
            repository_name=repository.name,
            base_commit_sha=base_commit_sha,
            patches=tuple(patches),
        )


def get_execution_service() -> ExecutionService:

    return ExecutionService()

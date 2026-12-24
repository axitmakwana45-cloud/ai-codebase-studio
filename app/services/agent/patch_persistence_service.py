from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.agent_step import AgentStep
from app.models.agent_patch import AgentPatch

from app.schemas.agent_patch import (
    ValidatedPatchSet,
    StoredPatchResponse,
    StoredPatchListResponse,
    PatchReviewMetadata,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.patch_validator import (
    PatchValidator,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalService,
)


# ==========================================
# Exceptions
# ==========================================

class PatchPersistenceError(Exception):
    """Base patch persistence exception."""


class PatchNotFoundError(PatchPersistenceError):
    """Patch or task was not found."""


class InvalidPatchStateError(PatchPersistenceError):
    """Task or step cannot accept generated patches."""


class DuplicatePatchGenerationError(
    PatchPersistenceError
):
    """Patches already exist for this step."""


class InvalidStoredPatchError(PatchPersistenceError):
    """Stored patch metadata is invalid."""


# ==========================================
# Patch persistence service
# ==========================================

class PatchPersistenceService:

    def __init__(
        self,
        patch_validator: PatchValidator | None = None,
    ):

        self.patch_validator = (
            patch_validator or PatchValidator()
        )

    # ==========================================
    # Task ownership
    # ==========================================

    @staticmethod
    def _get_task(
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        for_update: bool = False,
    ) -> AgentTask:

        statement = (
            select(AgentTask)
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
            )
            .execution_options(
                populate_existing=True
            )
        )

        if for_update:

            statement = statement.with_for_update()

        task = db.scalar(statement)

        if task is None:

            raise PatchNotFoundError(
                "Agent task not found."
            )

        return task

    # ==========================================
    # Step validation
    # ==========================================

    @staticmethod
    def _get_step(
        db: Session,
        *,
        task_id: UUID,
        step_id: UUID,
    ) -> AgentStep:

        step = db.scalar(
            select(AgentStep)
            .where(
                AgentStep.id == step_id,
                AgentStep.task_id == task_id,
            )
            .with_for_update()
            .execution_options(
                populate_existing=True
            )
        )

        if step is None:

            raise PatchNotFoundError(
                "Agent step not found."
            )

        if (
            step.step_type != "generate_patch"
            or step.status not in {
                "pending",
                "running",
            }
        ):
            raise InvalidPatchStateError(
                "Invalid patch generation step."
            )

        return step

    # ==========================================
    # Response mapping
    # ==========================================

    @staticmethod
    def _map_patch(
        patch: AgentPatch,
    ) -> StoredPatchResponse:

        try:

            metadata = (
                PatchReviewMetadata.model_validate(
                    patch.patch_metadata
                )
            )

            return StoredPatchResponse(
                id=patch.id,
                task_id=patch.task_id,
                step_id=patch.step_id,
                file_path=patch.file_path,
                operation=patch.operation,
                status=patch.status,
                base_commit_sha=patch.base_commit_sha,
                description=patch.description,
                original_content=patch.original_content,
                proposed_content=patch.proposed_content,
                original_content_hash=(
                    patch.original_content_hash
                ),
                original_blob_sha=patch.original_blob_sha,
                diff=patch.diff,
                metadata=metadata,
                created_at=patch.created_at,
                updated_at=patch.updated_at,
            )

        except (ValueError, TypeError) as exc:

            raise InvalidStoredPatchError(
                "Invalid stored patch metadata."
            ) from exc

    @staticmethod
    def _build_list_response(
        task_id: UUID,
        patches: list[StoredPatchResponse],
    ) -> StoredPatchListResponse:

        return StoredPatchListResponse(
            task_id=task_id,
            patches=patches,
            count=len(patches),
            total_additions=sum(
                patch.metadata.statistics.additions
                for patch in patches
            ),
            total_deletions=sum(
                patch.metadata.statistics.deletions
                for patch in patches
            ),
        )

    # ==========================================
    # Save validated patches
    # ==========================================

    def save_patches(
        self,
        db: Session,
        *,
        user_id: int,
        validated: ValidatedPatchSet,
        allowed_paths: list[str],
    ) -> StoredPatchListResponse:

        if not isinstance(
            validated,
            ValidatedPatchSet,
        ):
            raise InvalidPatchStateError(
                "Validated patch set is required."
            )

        patch_set = validated.patch_set

        self.patch_validator.validate(
            patch_set,
            allowed_paths=allowed_paths,
        )

        if (
            validated.verified_commit_sha
            != patch_set.indexed_commit_sha
        ):
            raise InvalidPatchStateError(
                "Validated revision mismatch."
            )

        validation_paths = tuple(
            result.file_path
            for result in validated.validation_results
        )

        patch_paths = tuple(
            patch.file_path
            for patch in patch_set.patches
        )

        if validation_paths != patch_paths:

            raise InvalidPatchStateError(
                "Patch validation results mismatch."
            )

        if any(
            not result.conflict_free
            for result in validated.validation_results
        ):
            raise InvalidPatchStateError(
                "Conflicting patches cannot be saved."
            )

        validation_map = {
            result.file_path: result
            for result in validated.validation_results
        }

        with db.begin_nested():

            # Lock the task to serialize persistence.

            task = self._get_task(
                db,
                user_id=user_id,
                task_id=patch_set.task_id,
                for_update=True,
            )

            if (
                task.status not in {
                    "queued",
                    "running",
                }
                or task.conversation_id is None
                or task.repository_id
                != patch_set.repository_id
                or not isinstance(
                    task.plan_data,
                    dict,
                )
            ):
                raise InvalidPatchStateError(
                    "Task is unavailable for patch storage."
                )

            conversation = (
                ConversationService.get_active_conversation(
                    db,
                    user_id=user_id,
                    conversation_id=task.conversation_id,
                )
            )

            if (
                conversation.repository_id
                != task.repository_id
            ):
                raise InvalidPatchStateError(
                    "Task repository mismatch."
                )

            if (
                task.plan_data.get(
                    "indexed_commit_sha"
                )
                != patch_set.indexed_commit_sha
            ):
                raise InvalidPatchStateError(
                    "Stored plan revision mismatch."
                )

            step = self._get_step(
                db,
                task_id=task.id,
                step_id=patch_set.step_id,
            )

            # Recheck planned target paths.

            if not isinstance(
                step.input_data,
                dict,
            ):
                raise InvalidPatchStateError(
                    "Invalid stored step input."
                )

            arguments = step.input_data.get(
                "tool_arguments"
            )

            if not isinstance(arguments, dict):

                raise InvalidPatchStateError(
                    "Invalid stored tool arguments."
                )

            planned_paths = arguments.get(
                "target_files",
                [],
            )

            if planned_paths and not set(
                allowed_paths
            ).issubset(planned_paths):

                raise InvalidPatchStateError(
                    "Target files are outside the plan."
                )

            # Confirm indexed revision again.

            current_revision = (
                AgentRetrievalService._get_indexed_revision(
                    db,
                    repository_id=task.repository_id,
                )
            )

            if (
                current_revision
                != patch_set.indexed_commit_sha
            ):
                raise InvalidPatchStateError(
                    "Repository revision has changed."
                )

            # Prevent duplicate patches for a step.

            existing_patch = db.scalar(
                select(AgentPatch.id)
                .where(
                    AgentPatch.task_id == task.id,
                    AgentPatch.step_id == step.id,
                )
                .limit(1)
            )

            if existing_patch is not None:

                raise DuplicatePatchGenerationError(
                    "Patches already exist for this step."
                )

            stored_patches = []

            for patch in patch_set.patches:

                metadata = PatchReviewMetadata(
                    summary=patch_set.summary,
                    statistics=patch.statistics,
                    validation=validation_map[
                        patch.file_path
                    ],
                    provider=patch_set.provider,
                    model=patch_set.model,
                )

                record = AgentPatch(
                    task_id=task.id,
                    step_id=step.id,
                    file_path=patch.file_path,
                    operation=patch.operation,
                    base_commit_sha=(
                        patch_set.indexed_commit_sha
                    ),
                    original_content=(
                        patch.original_content
                    ),
                    proposed_content=(
                        patch.proposed_content
                    ),
                    original_content_hash=(
                        patch.original_content_hash
                    ),
                    original_blob_sha=(
                        patch.original_blob_sha
                    ),
                    description=patch.description,
                    diff=patch.diff,
                    status="proposed",
                    patch_metadata=metadata.model_dump(
                        mode="json"
                    ),
                )

                db.add(record)

                stored_patches.append(record)

            db.flush()

            responses = [
                self._map_patch(patch)
                for patch in stored_patches
            ]

            result = self._build_list_response(
                task.id,
                responses,
            )

        # Caller owns the outer transaction.

        return result

    # ==========================================
    # Retrieve individual patch
    # ==========================================

    def get_patch(
        self,
        db: Session,
        *,
        user_id: int,
        patch_id: UUID,
    ) -> StoredPatchResponse:

        patch = db.scalar(
            select(AgentPatch)
            .join(
                AgentTask,
                AgentTask.id == AgentPatch.task_id,
            )
            .where(
                AgentPatch.id == patch_id,
                AgentTask.user_id == user_id,
                AgentPatch.patch_metadata.is_not(None),
            )
        )

        if patch is None:

            raise PatchNotFoundError(
                "Patch not found."
            )

        return self._map_patch(patch)

    # ==========================================
    # Retrieve task patches
    # ==========================================

    def list_patches(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
    ) -> StoredPatchListResponse:

        task = self._get_task(
            db,
            user_id=user_id,
            task_id=task_id,
        )

        records = db.scalars(
            select(AgentPatch)
            .where(
                AgentPatch.task_id == task.id,
                AgentPatch.patch_metadata.is_not(None),
            )
            .order_by(
                AgentPatch.created_at.asc(),
                AgentPatch.id.asc(),
            )
        ).all()

        patches = [
            self._map_patch(record)
            for record in records
        ]

        return self._build_list_response(
            task.id,
            patches,
        )


def get_patch_persistence_service():

    return PatchPersistenceService()
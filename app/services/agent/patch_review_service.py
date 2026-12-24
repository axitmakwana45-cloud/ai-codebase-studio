
import hmac

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_task import AgentTask
from app.models.repository import Repository

from app.schemas.agent_approval import (
    PatchPreviewResponse,
)

from app.schemas.agent_execution import (
    StoredExecutionResponse,
)

from app.schemas.agent_codegen import MAX_TARGET_FILES

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
    PatchPersistenceError,
)

from app.services.agent.execution_persistence_service import (
    ExecutionPersistenceService,
    ExecutionPersistenceError,
)

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)

# ==========================================
# Exceptions
# ==========================================

class PatchReviewError(Exception):
    """Base patch review exception."""

class PatchReviewNotFoundError(PatchReviewError):
    """Task, repository or execution not found."""

class InvalidPatchReviewError(PatchReviewError):
    """Patch set cannot be reviewed safely."""

# ==========================================
# Patch review service
# ==========================================

class PatchReviewService:

    def __init__(
        self,
        patch_persistence_service=None,
        execution_persistence_service=None,
    ):

        self.patch_persistence_service = (
            patch_persistence_service
            or PatchPersistenceService()
        )

        self.execution_persistence_service = (
            execution_persistence_service
            or ExecutionPersistenceService()
        )

    @staticmethod
    def _get_owned_task(
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
    ) -> AgentTask:

        task = db.scalar(
            select(AgentTask)
            .join(
                Repository,
                Repository.id == AgentTask.repository_id,
            )
            .where(
                AgentTask.id == task_id,
                AgentTask.user_id == user_id,
                Repository.user_id == user_id,
            )
            .execution_options(
                populate_existing=True
            )
        )

        if task is None:
            raise PatchReviewNotFoundError(
                "Agent task not found."
            )

        return task

    @staticmethod
    def _verification_status(
        execution: StoredExecutionResponse,
    ) -> str:

        if (
            execution.completed_at is None
            or execution.error_message is not None
        ):
            return "blocked"

        if (
            execution.status == "passed"
            and execution.exit_code == 0
        ):
            return "passed"

        # Pytest exit code 5: no tests collected.
        # This is not a successful verification.
        if (
            execution.status == "error"
            and execution.exit_code == 5
        ):
            return "no_tests"

        return "blocked"

    def build_preview(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        execution_id: UUID,
        expected_patch_status: str = "proposed",
    ) -> PatchPreviewResponse:

        if expected_patch_status not in {
            "proposed",
            "accepted",
        }:
            raise InvalidPatchReviewError(
                "Invalid expected patch status."
            )
        task = self._get_owned_task(
            db,
            user_id=user_id,
            task_id=task_id,
        )

        # 1. Retrieve selected execution.

        try:
            execution = (
                self.execution_persistence_service
                .get_execution(
                    db,
                    user_id=user_id,
                    execution_id=execution_id,
                )
            )

        except ExecutionPersistenceError as exc:
            raise PatchReviewNotFoundError(
                "Execution not found."
            ) from exc

        if execution.task_id != task.id:
            raise PatchReviewNotFoundError(
                "Execution not found for this task."
            )

        # 2. Validate exact execution patch IDs.

        patch_ids = execution.patch_ids

        if (
            not patch_ids
            or len(patch_ids) > MAX_TARGET_FILES
            or len(patch_ids) != len(set(patch_ids))
        ):
            raise InvalidPatchReviewError(
                "Invalid execution patch set."
            )

        # 3. Retrieve only the tested patches.

        patches = []

        for patch_id in patch_ids:

            try:
                patch = (
                    self.patch_persistence_service
                    .get_patch(
                        db,
                        user_id=user_id,
                        patch_id=patch_id,
                    )
                )

            except PatchPersistenceError as exc:
                raise InvalidPatchReviewError(
                    "Execution patch is unavailable."
                ) from exc

            if patch.task_id != task.id:
                raise InvalidPatchReviewError(
                    "Patch task mismatch."
                )

            if (
                patch.base_commit_sha
                != execution.base_commit_sha
            ):
                raise InvalidPatchReviewError(
                    "Patch revision mismatch."
                )

            patches.append(patch)

        # 4. Validate patch paths.

        normalized_paths = [
            patch.file_path.casefold()
            for patch in patches
        ]

        if len(normalized_paths) != len(
            set(normalized_paths)
        ):
            raise InvalidPatchReviewError(
                "Duplicate patch target paths."
            )

        # 5. Calculate current patch fingerprint.

        patch_hash = calculate_patch_fingerprint(
            patches
        )

        blocking_reasons = []
        warnings = []

        if task.status not in {
            "queued",
            "running",
            "completed",
        }:
            blocking_reasons.append(
                "Task is unavailable for approval."
            )

        if any(
            patch.status != expected_patch_status
            for patch in patches
        ):
            blocking_reasons.append(
                "One or more patches are unavailable "
                "for the requested operation."
            )

        if not execution.patch_hash:

            blocking_reasons.append(
                "Execution has no patch fingerprint. "
                "Re-run tests before approval."
            )

        elif not hmac.compare_digest(
            execution.patch_hash,
            patch_hash,
        ):

            blocking_reasons.append(
                "Patch contents changed after execution."
            )

        # 6. Determine verification status.

        verification_status = (
            self._verification_status(execution)
        )

        requires_acknowledgement = (
            verification_status == "no_tests"
        )

        if verification_status == "blocked":

            blocking_reasons.append(
                "Execution did not complete successfully."
            )

        elif requires_acknowledgement:

            warnings.append(
                "No tests were collected. "
                "The proposed changes are unverified."
            )

        if execution.output_truncated:

            warnings.append(
                "Test execution output was truncated."
            )

        # 7. Build review response.

        return PatchPreviewResponse(
            task_id=task.id,
            repository_id=task.repository_id,
            execution_id=execution.id,
            base_commit_sha=execution.base_commit_sha,
            patch_hash=patch_hash,
            patches=patches,
            files_changed=len(patches),
            total_additions=sum(
                patch.metadata.statistics.additions
                for patch in patches
            ),
            total_deletions=sum(
                patch.metadata.statistics.deletions
                for patch in patches
            ),
            execution=execution,
            verification_status=verification_status,
            can_approve=not blocking_reasons,
            requires_no_tests_acknowledgement=(
                requires_acknowledgement
            ),
            blocking_reasons=blocking_reasons,
            warnings=warnings,
        )

def get_patch_review_service():

    return PatchReviewService()
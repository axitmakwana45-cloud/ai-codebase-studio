
import hmac

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_approval import AgentApproval
from app.models.agent_task import AgentTask
from app.models.agent_patch import AgentPatch
from app.models.repository import Repository

from app.schemas.agent_approval import (
    ApprovalCreateRequest,
    ApprovalReviewRequest,
    ApprovalRejectRequest,
    ApprovalResponse,
)

from app.services.agent.patch_review_service import (
    PatchReviewService,
    PatchReviewNotFoundError,
    InvalidPatchReviewError,
)


# ==========================================
# Exceptions
# ==========================================

class ApprovalServiceError(Exception):
    """Base approval service exception."""


class ApprovalNotFoundError(ApprovalServiceError):
    """Approval or task was not found."""


class InvalidApprovalStateError(ApprovalServiceError):
    """Approval lifecycle transition is invalid."""


class DuplicateApprovalError(ApprovalServiceError):
    """An active approval already exists."""


class ApprovalVerificationError(ApprovalServiceError):
    """Patch verification failed."""


# ==========================================
# Approval service
# ==========================================

class ApprovalService:

    ACTIVE_STATUSES = (
        "pending",
        "approved",
        "applying",
    )

    def __init__(
        self,
        patch_review_service: PatchReviewService | None = None,
    ):

        self.patch_review_service = (
            patch_review_service
            or PatchReviewService()
        )

    # ==========================================
    # Retrieve owned task
    # ==========================================

    def _get_owned_task(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        lock: bool = False,
    ) -> AgentTask:

        stmt = (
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

        if lock:

            stmt = stmt.with_for_update(
                of=AgentTask
            )

        task = db.scalar(stmt)

        if task is None:

            raise ApprovalNotFoundError(
                "Requested task was not found."
            )

        return task

    # ==========================================
    # Retrieve owned approval
    # ==========================================

    def _get_owned_approval(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        lock: bool = False,
    ) -> AgentApproval:

        stmt = (
            select(AgentApproval)
            .join(
                AgentTask,
                AgentTask.id == AgentApproval.task_id,
            )
            .join(
                Repository,
                Repository.id == AgentApproval.repository_id,
            )
            .where(
                AgentApproval.id == approval_id,
                AgentApproval.user_id == user_id,
                AgentTask.user_id == user_id,
                Repository.user_id == user_id,
                AgentTask.repository_id
                == AgentApproval.repository_id,
            )
            .execution_options(
                populate_existing=True
            )
        )

        if lock:

            stmt = stmt.with_for_update(
                of=AgentApproval
            )

        approval = db.scalar(stmt)

        if approval is None:

            raise ApprovalNotFoundError(
                "Requested approval was not found."
            )

        return approval

    # ==========================================
    # Consistent locking order
    # ==========================================

    def _lock_approval(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
    ) -> AgentApproval:

        approval = self._get_owned_approval(
            db,
            user_id=user_id,
            approval_id=approval_id,
        )

        self._get_owned_task(
            db,
            user_id=user_id,
            task_id=approval.task_id,
            lock=True,
        )

        return self._get_owned_approval(
            db,
            user_id=user_id,
            approval_id=approval_id,
            lock=True,
        )

    # ==========================================
    # Lock exact patch set
    # ==========================================

    def _lock_patches(
        self,
        db: Session,
        *,
        task_id: UUID,
        patch_ids: list[UUID],
    ) -> list[AgentPatch]:

        if not patch_ids:

            raise ApprovalVerificationError(
                "Approval patch set is empty."
            )

        if len(patch_ids) != len(set(patch_ids)):

            raise ApprovalVerificationError(
                "Duplicate patch identifiers."
            )

        stmt = (
            select(AgentPatch)
            .where(
                AgentPatch.task_id == task_id,
                AgentPatch.id.in_(patch_ids),
            )
            .order_by(AgentPatch.id)
            .execution_options(
                populate_existing=True
            )
            .with_for_update()
        )

        patches = list(
            db.scalars(stmt).all()
        )

        if len(patches) != len(patch_ids):

            raise ApprovalVerificationError(
                "Approval patch set is unavailable."
            )

        return patches

    # ==========================================
    # Build verified preview
    # ==========================================

    def _build_preview(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        execution_id: UUID,
    ):

        try:

            return self.patch_review_service.build_preview(
                db,
                user_id=user_id,
                task_id=task_id,
                execution_id=execution_id,
            )

        except PatchReviewNotFoundError as exc:

            raise ApprovalNotFoundError(
                "Requested review resource was not found."
            ) from exc

        except InvalidPatchReviewError as exc:

            raise ApprovalVerificationError(
                str(exc)
            ) from exc

    # ==========================================
    # Create approval
    # ==========================================

    def create_approval(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        request: ApprovalCreateRequest,
    ) -> ApprovalResponse:

        task = self._get_owned_task(
            db,
            user_id=user_id,
            task_id=task_id,
            lock=True,
        )

        existing = db.scalar(
            select(AgentApproval.id)
            .where(
                AgentApproval.task_id == task_id,
                AgentApproval.status.in_(
                    self.ACTIVE_STATUSES
                ),
            )
            .limit(1)
        )

        if existing is not None:

            raise DuplicateApprovalError(
                "An active approval already exists "
                "for this task."
            )

        preview = self._build_preview(
            db,
            user_id=user_id,
            task_id=task_id,
            execution_id=request.execution_id,
        )

        patch_ids = [
            patch.id
            for patch in preview.patches
        ]

        self._lock_patches(
            db,
            task_id=task_id,
            patch_ids=patch_ids,
        )

        # Rebuild after acquiring patch locks.

        preview = self._build_preview(
            db,
            user_id=user_id,
            task_id=task_id,
            execution_id=request.execution_id,
        )

        if not preview.can_approve:

            raise ApprovalVerificationError(
                "; ".join(preview.blocking_reasons)
                or "Patch verification failed."
            )

        if set(patch_ids) != {
            patch.id for patch in preview.patches
        }:

            raise ApprovalVerificationError(
                "Execution patch set changed."
            )

        approval = AgentApproval(
            task_id=task.id,
            user_id=user_id,
            repository_id=task.repository_id,
            execution_id=request.execution_id,
            patch_ids=[
                str(patch.id)
                for patch in preview.patches
            ],
            patch_hash=preview.patch_hash,
            base_commit_sha=preview.base_commit_sha,
            status="pending",
            acknowledge_no_tests=False,
        )

        db.add(approval)
        db.flush()
        db.refresh(approval)

        return ApprovalResponse.model_validate(
            approval
        )

    # ==========================================
    # Retrieve approval
    # ==========================================

    def get_approval(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
    ) -> ApprovalResponse:

        approval = self._get_owned_approval(
            db,
            user_id=user_id,
            approval_id=approval_id,
        )

        return ApprovalResponse.model_validate(
            approval
        )

    # ==========================================
    # Approve exact patch set
    # ==========================================

    def approve(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        request: ApprovalReviewRequest,
    ) -> ApprovalResponse:

        approval = self._lock_approval(
            db,
            user_id=user_id,
            approval_id=approval_id,
        )

        if approval.status != "pending":

            raise InvalidApprovalStateError(
                "Only pending approvals can be approved."
            )

        if not hmac.compare_digest(
            approval.patch_hash,
            request.expected_patch_hash,
        ):

            raise ApprovalVerificationError(
                "Reviewed patch fingerprint does not match."
            )

        patch_ids = [
            UUID(value)
            for value in approval.patch_ids
        ]

        patches = self._lock_patches(
            db,
            task_id=approval.task_id,
            patch_ids=patch_ids,
        )

        preview = self._build_preview(
            db,
            user_id=user_id,
            task_id=approval.task_id,
            execution_id=approval.execution_id,
        )

        if not preview.can_approve:

            raise ApprovalVerificationError(
                "; ".join(preview.blocking_reasons)
                or "Patch verification failed."
            )

        if preview.base_commit_sha != (
            approval.base_commit_sha
        ):

            raise ApprovalVerificationError(
                "Base commit has changed."
            )

        if set(patch_ids) != {
            patch.id for patch in preview.patches
        }:

            raise ApprovalVerificationError(
                "Approval patch set has changed."
            )

        if not hmac.compare_digest(
            approval.patch_hash,
            preview.patch_hash,
        ):

            raise ApprovalVerificationError(
                "Patch contents have changed."
            )

        if (
            preview.requires_no_tests_acknowledgement
            and not request.acknowledge_no_tests
        ):

            raise ApprovalVerificationError(
                "Explicit acknowledgement is required "
                "because no tests were collected."
            )

        if any(
            patch.status != "proposed"
            for patch in patches
        ):

            raise InvalidApprovalStateError(
                "Only proposed patches can be accepted."
            )

        for patch in patches:

            patch.status = "accepted"

        approval.status = "approved"

        approval.review_comment = (
            request.review_comment
        )

        approval.acknowledge_no_tests = (
            preview.requires_no_tests_acknowledgement
            and request.acknowledge_no_tests
        )

        approval.reviewed_at = datetime.now(
            timezone.utc
        )

        db.flush()
        db.refresh(approval)

        return ApprovalResponse.model_validate(
            approval
        )

    # ==========================================
    # Reject approval
    # ==========================================

    def reject(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        request: ApprovalRejectRequest,
    ) -> ApprovalResponse:

        approval = self._lock_approval(
            db,
            user_id=user_id,
            approval_id=approval_id,
        )

        if approval.status != "pending":

            raise InvalidApprovalStateError(
                "Only pending approvals can be rejected."
            )

        patches = self._lock_patches(
            db,
            task_id=approval.task_id,
            patch_ids=[
                UUID(value)
                for value in approval.patch_ids
            ],
        )

        if any(
            patch.status != "proposed"
            for patch in patches
        ):

            raise InvalidApprovalStateError(
                "Patch state no longer permits rejection."
            )

        for patch in patches:

            patch.status = "rejected"

        approval.status = "rejected"

        approval.review_comment = (
            request.review_comment
        )

        approval.reviewed_at = datetime.now(
            timezone.utc
        )

        db.flush()
        db.refresh(approval)

        return ApprovalResponse.model_validate(
            approval
        )


def get_approval_service() -> ApprovalService:

    return ApprovalService()


import logging

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Header,
    status,
)

from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import Usermodel

from app.api.v1.agent_patch import (
    get_github_access_token,
    map_patch_exception,
)

from app.schemas.agent_approval import (
    ApprovalCreateRequest,
    ApprovalReviewRequest,
    ApprovalRejectRequest,
    ApprovalResponse,
    ApprovalApplyResponse,
    PatchPreviewResponse,
)

from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    InvalidApprovalStateError,
    DuplicateApprovalError,
    ApprovalVerificationError,
    get_approval_service,
)

from app.services.agent.patch_review_service import (
    PatchReviewService,
    PatchReviewNotFoundError,
    InvalidPatchReviewError,
    get_patch_review_service,
)

from app.services.agent.github_application_service import (
    GitHubApplicationService,
    GitHubApplicationError,
    GitHubApplicationPermissionError,
    GitHubApplicationRevisionError,
    GitHubApplicationConflictError,
    GitHubApplicationUncertainError,
    get_github_application_service,
)

from app.services.agent.execution_service import (
    ExecutionNotFoundError,
    InvalidExecutionStateError,
    ExecutionRevisionError,
)

from app.services.agent.workspace_service import (
    WorkspaceError,
)

from app.services.agent.patch_application_service import (
    PatchApplicationError,
)

from app.services.github.client import GitHubClient


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/agent",
    tags=["Agent Approvals"],
)


# ==========================================
# CSRF protection for mutation endpoints
# ==========================================

def require_agent_action_header(
    x_agent_action: str = Header(default=""),
):

    if x_agent_action != "confirmed":

        raise HTTPException(
            status_code=403,
            detail="Required agent action header is missing.",
        )


# ==========================================
# Exception mapping
# ==========================================

def map_approval_exception(
    exc: Exception,
) -> HTTPException:

    if isinstance(exc, HTTPException):

        return exc

    if isinstance(
        exc,
        (
            ApprovalNotFoundError,
            PatchReviewNotFoundError,
            ExecutionNotFoundError,
        ),
    ):

        return HTTPException(
            status_code=404,
            detail="Requested approval resource not found.",
        )

    if isinstance(
        exc,
        GitHubApplicationPermissionError,
    ):

        return HTTPException(
            status_code=403,
            detail=str(exc),
        )

    if isinstance(
        exc,
        (
            InvalidApprovalStateError,
            DuplicateApprovalError,
            ApprovalVerificationError,
            InvalidPatchReviewError,
            InvalidExecutionStateError,
            ExecutionRevisionError,
            GitHubApplicationRevisionError,
            GitHubApplicationConflictError,
        ),
    ):

        return HTTPException(
            status_code=409,
            detail=str(exc),
        )

    if isinstance(
        exc,
        GitHubApplicationUncertainError,
    ):

        return HTTPException(
            status_code=503,
            detail=(
                "GitHub application outcome is uncertain. "
                "Retrieve the approval and reconcile it."
            ),
        )

    if isinstance(
        exc,
        (
            WorkspaceError,
            PatchApplicationError,
        ),
    ):

        return HTTPException(
            status_code=409,
            detail="Repository snapshot or patch validation failed.",
        )

    if isinstance(exc, GitHubApplicationError):

        return HTTPException(
            status_code=502,
            detail="GitHub patch application failed.",
        )

    mapped = map_patch_exception(exc)

    if mapped is not None:

        return mapped

    return HTTPException(
        status_code=500,
        detail="Unable to process agent approval.",
    )


def handle_approval_error(
    db: Session,
    exc: Exception,
):

    db.rollback()

    mapped = map_approval_exception(exc)

    if mapped.status_code >= 500:

        logger.error(
            "Approval API failed: %s",
            type(exc).__name__,
        )

    if mapped is exc:

        raise exc

    raise mapped from exc


# ==========================================
# Preview tested patches
# ==========================================

@router.get(
    "/tasks/{task_id}/preview",
    response_model=PatchPreviewResponse,
)
def preview_task_patches(
    task_id: UUID,
    execution_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: PatchReviewService = Depends(
        get_patch_review_service
    ),
):

    try:

        return service.build_preview(
            db,
            user_id=current_user.id,
            task_id=task_id,
            execution_id=execution_id,
        )

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Create approval
# ==========================================

@router.post(
    "/tasks/{task_id}/approvals",
    response_model=ApprovalResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_agent_action_header)
    ],
)
def create_approval(
    task_id: UUID,
    payload: ApprovalCreateRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ApprovalService = Depends(
        get_approval_service
    ),
):

    try:

        result = service.create_approval(
            db,
            user_id=current_user.id,
            task_id=task_id,
            request=payload,
        )

        db.commit()

        return result

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Retrieve approval
# ==========================================

@router.get(
    "/approvals/{approval_id}",
    response_model=ApprovalResponse,
)
def get_approval(
    approval_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ApprovalService = Depends(
        get_approval_service
    ),
):

    try:

        return service.get_approval(
            db,
            user_id=current_user.id,
            approval_id=approval_id,
        )

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Approve patches
# ==========================================

@router.post(
    "/approvals/{approval_id}/approve",
    response_model=ApprovalResponse,
    dependencies=[
        Depends(require_agent_action_header)
    ],
)
def approve_patches(
    approval_id: UUID,
    payload: ApprovalReviewRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ApprovalService = Depends(
        get_approval_service
    ),
):

    try:

        result = service.approve(
            db,
            user_id=current_user.id,
            approval_id=approval_id,
            request=payload,
        )

        db.commit()

        return result

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Reject patches
# ==========================================

@router.post(
    "/approvals/{approval_id}/reject",
    response_model=ApprovalResponse,
    dependencies=[
        Depends(require_agent_action_header)
    ],
)
def reject_patches(
    approval_id: UUID,
    payload: ApprovalRejectRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ApprovalService = Depends(
        get_approval_service
    ),
):

    try:

        result = service.reject(
            db,
            user_id=current_user.id,
            approval_id=approval_id,
            request=payload,
        )

        db.commit()

        return result

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Apply approved patches
# ==========================================

@router.post(
    "/approvals/{approval_id}/apply",
    response_model=ApprovalApplyResponse,
    dependencies=[
        Depends(require_agent_action_header)
    ],
)
async def apply_approved_patches(
    approval_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: GitHubApplicationService = Depends(
        get_github_application_service
    ),
):

    try:

        user_id = current_user.id

        access_token = get_github_access_token(
            db,
            user_id=user_id,
        )

        async with GitHubClient(
            access_token
        ) as github_client:

            return await service.apply(
                db,
                user_id=user_id,
                approval_id=approval_id,
                github_client=github_client,
            )

    except Exception as exc:

        handle_approval_error(db, exc)


# ==========================================
# Reconcile uncertain application
# ==========================================

@router.post(
    "/approvals/{approval_id}/reconcile",
    response_model=ApprovalApplyResponse,
    dependencies=[
        Depends(require_agent_action_header)
    ],
)
async def reconcile_application(
    approval_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: GitHubApplicationService = Depends(
        get_github_application_service
    ),
):

    try:

        user_id = current_user.id

        access_token = get_github_access_token(
            db,
            user_id=user_id,
        )

        async with GitHubClient(
            access_token
        ) as github_client:

            return await service.reconcile(
                db,
                user_id=user_id,
                approval_id=approval_id,
                github_client=github_client,
            )

    except Exception as exc:

        handle_approval_error(db, exc)

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.user import Usermodel
from app.models.oauth_account import OAuthAccount

from app.schemas.agent_patch import (
    PatchGenerationRequest,
    StoredPatchResponse,
    StoredPatchListResponse,
)

from app.services.github.client import (
    GitHubClient,
    GitHubAPIError,
)

from app.services.agent.patch_generation_service import (
    PatchGenerationService,
    get_patch_generation_service,
)

from app.services.agent.patch_persistence_service import (
    PatchPersistenceService,
    PatchNotFoundError,
    InvalidPatchStateError,
    InvalidStoredPatchError,
    DuplicatePatchGenerationError,
    get_patch_persistence_service,
)

from app.services.agent.code_generation_service import (
    CodeGenerationError,
    InvalidCodeGenerationRequestError,
    InvalidGeneratedCodeError,
    CodeGenerationRevisionError,
)

from app.services.agent.diff_builder import (
    DiffBuilderError,
)

from app.services.agent.patch_validator import (
    PatchValidationError,
)

from app.services.agent.patch_conflict_service import (
    PatchConflictError,
    PatchRevisionConflictError,
    PatchFileConflictError,
    PatchSyntaxError,
    PatchRepositoryError,
)

from app.services.agent.file_context_service import (
    FileContextError,
    FileContextLimitError,
    InvalidFileContextError,
)

from app.services.agent.code_generation_prompt_builder import (
    CodeGenerationPromptError,
)

from app.services.agent.plan_persistence_service import (
    StoredPlanNotFoundError,
    InvalidStoredPlanError,
)

from app.services.agent.retrieval_service import (
    RepositoryNotIndexedError,
    RepositoryIndexBusyError,
    RepositoryRevisionChangedError,
    AgentRetrievalExecutionError,
)

from app.services.ai.llm_gateway import (
    AIModelNotConfiguredError,
)

from app.services.ai.providers.base import (
    LLMProviderError,
    LLMAuthenticationError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMProviderUnavailableError,
)

from app.api.v1.agent_chat import (
    map_agent_exception,
)

import logging


logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/agent",
    tags=["Agent Patches"],
)


# ==========================================
# GitHub authentication
# ==========================================

def get_github_access_token(
    db: Session,
    *,
    user_id: int,
) -> str:

    oauth_account = (
        db.query(OAuthAccount)
        .filter(
            OAuthAccount.user_id == user_id,
            OAuthAccount.provider == "github",
        )
        .first()
    )

    if (
        oauth_account is None
        or not oauth_account.access_token
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "GitHub account is not connected. "
                "Please connect GitHub first."
            ),
        )

    return oauth_account.access_token


# ==========================================
# Exception mapping
# ==========================================

def map_patch_exception(
    exc: Exception,
) -> HTTPException:

    if isinstance(exc, HTTPException):

        return exc

    # --------------------------------------
    # GitHub errors
    # --------------------------------------

    if isinstance(exc, GitHubAPIError):

        if exc.status_code == 401:

            return HTTPException(
                status_code=401,
                detail=(
                    "GitHub authorization failed. "
                    "Please reconnect GitHub."
                ),
            )

        if exc.status_code == 429 or (
            exc.status_code == 403
            and exc.message == "GitHub API rate limit reached"
        ):

            return HTTPException(
                status_code=429,
                detail="GitHub API rate limit reached.",
            )

        if exc.status_code == 403:

            return HTTPException(
                status_code=403,
                detail="GitHub repository access denied.",
            )

        if exc.status_code == 404:

            return HTTPException(
                status_code=404,
                detail=(
                    "GitHub resource not found "
                    "or not accessible."
                ),
            )

        return HTTPException(
            status_code=502,
            detail="GitHub API request failed.",
        )

    # --------------------------------------
    # Resource ownership and existence
    # --------------------------------------

    if isinstance(
        exc,
        (
            PatchNotFoundError,
            StoredPlanNotFoundError,
        ),
    ):

        return HTTPException(
            status_code=404,
            detail="Requested agent resource not found.",
        )

    # --------------------------------------
    # State and revision conflicts
    # --------------------------------------

    if isinstance(
        exc,
        (
            InvalidPatchStateError,
            DuplicatePatchGenerationError,
            PatchRevisionConflictError,
            PatchFileConflictError,
            CodeGenerationRevisionError,
            RepositoryNotIndexedError,
            RepositoryIndexBusyError,
            RepositoryRevisionChangedError,
            AIModelNotConfiguredError,
        ),
    ):

        return HTTPException(
            status_code=409,
            detail=str(exc),
        )

    # --------------------------------------
    # Request validation
    # --------------------------------------

    if isinstance(
        exc,
        (
            ValidationError,
            InvalidCodeGenerationRequestError,
            InvalidFileContextError,
            FileContextLimitError,
            CodeGenerationPromptError,
        ),
    ):

        return HTTPException(
            status_code=422,
            detail=(
                "Invalid patch generation request "
                "or source context exceeds limits."
            ),
        )

    # --------------------------------------
    # Invalid generated code
    # --------------------------------------

    if isinstance(
        exc,
        (
            InvalidGeneratedCodeError,
            DiffBuilderError,
            PatchValidationError,
            PatchSyntaxError,
        ),
    ):

        return HTTPException(
            status_code=502,
            detail=(
                "Generated code failed patch validation."
            ),
        )

    # --------------------------------------
    # AI provider errors
    # --------------------------------------

    if isinstance(exc, LLMAuthenticationError):

        return HTTPException(
            status_code=422,
            detail="AI provider authentication failed.",
        )

    if isinstance(exc, LLMRateLimitError):

        return HTTPException(
            status_code=429,
            detail="AI provider rate limit reached.",
        )

    if isinstance(exc, LLMTimeoutError):

        return HTTPException(
            status_code=504,
            detail="AI provider request timed out.",
        )

    if isinstance(exc, LLMProviderUnavailableError):

        return HTTPException(
            status_code=503,
            detail="AI provider is temporarily unavailable.",
        )

    if isinstance(exc, LLMProviderError):

        return HTTPException(
            status_code=502,
            detail="AI provider request failed.",
        )

    # --------------------------------------
    # Source retrieval failures
    # --------------------------------------

    if isinstance(
        exc,
        (
            FileContextError,
            PatchRepositoryError,
            PatchConflictError,
            CodeGenerationError,
            AgentRetrievalExecutionError,
        ),
    ):

        return HTTPException(
            status_code=502,
            detail="Unable to generate or validate patches.",
        )

    # --------------------------------------
    # Database errors
    # --------------------------------------

    if isinstance(exc, IntegrityError):

        return HTTPException(
            status_code=409,
            detail="Patch storage conflict.",
        )

    if isinstance(
        exc,
        (
            InvalidStoredPatchError,
            InvalidStoredPlanError,
            SQLAlchemyError,
        ),
    ):

        return HTTPException(
            status_code=500,
            detail="Unable to process stored agent data.",
        )

    # Reuse existing agent error mapping
    # for conversation and other shared errors.

    return map_agent_exception(exc)


# ==========================================
# Generate and store patches
# ==========================================

@router.post(
    "/tasks/{task_id}/patches/generate",
    response_model=StoredPatchListResponse,
    status_code=status.HTTP_201_CREATED,
)
async def generate_task_patches(
    task_id: UUID,
    payload: PatchGenerationRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: PatchGenerationService = Depends(
        get_patch_generation_service
    ),
):

    try:

        # 1. Validate request.

        request = payload.to_codegen_request(
            task_id
        )

        # 2. Retrieve authenticated user's
        # GitHub access token.

        access_token = get_github_access_token(
            db,
            user_id=current_user.id,
        )

        # 3. Generate and validate patches.

        async with GitHubClient(
            access_token
        ) as github_client:

            result = await service.generate(
                db,
                user_id=current_user.id,
                request=request,
                github_client=github_client,
            )

        # 4. Commit only after successful
        # generation and persistence.

        db.commit()

        return result

    except Exception as exc:

        db.rollback()

        mapped = map_patch_exception(exc)

        if mapped.status_code >= 500:

            logger.error(
                "Patch generation failed: %s",
                type(exc).__name__,
            )

        if mapped is exc:
            raise

        raise mapped from exc


# ==========================================
# List task patches
# ==========================================

@router.get(
    "/tasks/{task_id}/patches",
    response_model=StoredPatchListResponse,
)
def list_task_patches(
    task_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: PatchPersistenceService = Depends(
        get_patch_persistence_service
    ),
):

    try:

        return service.list_patches(
            db,
            user_id=current_user.id,
            task_id=task_id,
        )

    except Exception as exc:

        db.rollback()

        mapped = map_patch_exception(exc)

        if mapped is exc:
            raise

        raise mapped from exc


# ==========================================
# Retrieve individual patch
# ==========================================

@router.get(
    "/patches/{patch_id}",
    response_model=StoredPatchResponse,
)
def get_patch(
    patch_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: PatchPersistenceService = Depends(
        get_patch_persistence_service
    ),
):

    try:

        return service.get_patch(
            db,
            user_id=current_user.id,
            patch_id=patch_id,
        )

    except Exception as exc:

        db.rollback()

        mapped = map_patch_exception(exc)

        if mapped is exc:
            raise

        raise mapped from exc
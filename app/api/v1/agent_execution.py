
import logging

from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.user import Usermodel

from app.schemas.agent_execution import (
    AgentExecutionRequest,
    StoredExecutionResponse,
    ExecutionListResponse,
)

from app.api.v1.agent_patch import (
    get_github_access_token,
    map_patch_exception,
)

from app.services.github.client import (
    GitHubClient,
)

from app.services.agent.execution_service import (
    ExecutionNotFoundError,
    InvalidExecutionStateError,
    ExecutionRevisionError,
)

from app.services.agent.execution_persistence_service import (
    ExecutionPersistenceService,
    StoredExecutionNotFoundError,
    InvalidStoredExecutionStateError,
    get_execution_persistence_service,
)

from app.services.agent.execution_orchestrator import (
    ExecutionOrchestrator,
    get_execution_orchestrator,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/agent",
    tags=["Agent Execution"],
)

# ==========================================
# Exception mapping
# ==========================================

def map_execution_exception(
    exc: Exception,
) -> HTTPException:

    if isinstance(exc, HTTPException):

        return exc

    if isinstance(
        exc,
        (
            ExecutionNotFoundError,
            StoredExecutionNotFoundError,
        ),
    ):

        return HTTPException(
            status_code=404,
            detail="Requested execution resource not found.",
        )

    if isinstance(
        exc,
        (
            InvalidExecutionStateError,
            ExecutionRevisionError,
            InvalidStoredExecutionStateError,
        ),
    ):

        return HTTPException(
            status_code=409,
            detail=str(exc),
        )

    if isinstance(exc, SQLAlchemyError):

        return HTTPException(
            status_code=500,
            detail="Unable to process execution data.",
        )

    mapped = map_patch_exception(exc)

    if mapped is not None:

        return mapped

    return HTTPException(
        status_code=500,
        detail="Agent execution failed.",
    )

# ==========================================
# Execute task patches
# ==========================================

@router.post(
    "/tasks/{task_id}/executions",
    response_model=StoredExecutionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def execute_task_patches(
    task_id: UUID,
    payload: AgentExecutionRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    orchestrator: ExecutionOrchestrator = Depends(
        get_execution_orchestrator
    ),
):

    try:

        access_token = get_github_access_token(
            db,
            user_id=current_user.id,
        )

        async with GitHubClient(
            access_token
        ) as github_client:

            return await orchestrator.execute(
                db,
                user_id=current_user.id,
                task_id=task_id,
                request=payload,
                github_client=github_client,
            )

    except Exception as exc:

        db.rollback()

        mapped = map_execution_exception(exc)

        if mapped.status_code >= 500:

            logger.error(
                "Agent execution API failed: %s",
                type(exc).__name__,
            )

        if mapped is exc:
            raise

        raise mapped from exc

# ==========================================
# List task executions
# ==========================================

@router.get(
    "/tasks/{task_id}/executions",
    response_model=ExecutionListResponse,
)
def list_task_executions(
    task_id: UUID,
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
    ),
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ExecutionPersistenceService = Depends(
        get_execution_persistence_service
    ),
):

    try:

        return service.list_executions(
            db,
            user_id=current_user.id,
            task_id=task_id,
            limit=limit,
            offset=offset,
        )

    except Exception as exc:

        db.rollback()

        mapped = map_execution_exception(exc)

        if mapped is exc:
            raise

        raise mapped from exc

# ==========================================
# Retrieve execution result
# ==========================================

@router.get(
    "/executions/{execution_id}",
    response_model=StoredExecutionResponse,
)
def get_execution(
    execution_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
    service: ExecutionPersistenceService = Depends(
        get_execution_persistence_service
    ),
):

    try:

        return service.get_execution(
            db,
            user_id=current_user.id,
            execution_id=execution_id,
        )

    except Exception as exc:

        db.rollback()

        mapped = map_execution_exception(exc)

        if mapped is exc:
            raise

        raise mapped from exc
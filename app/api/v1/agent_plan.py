from contextlib import contextmanager
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.user import Usermodel

from app.schemas.agent_plan import (
    AgentPlanRequest,
    StoredAgentPlanResponse,
    AgentPlanListResponse,
)

from app.api.v1.agent_chat import (
    map_agent_exception,
)

from app.services.agent.planning_service import (
    AgentPlanningService,
    InvalidAgentPlanningRequestError,
    InvalidAgentPlanResponseError,
    get_agent_planning_service,
)

from app.services.agent.planning_prompt_builder import (
    InvalidPlanningContextError,
    PlanningPromptBudgetExceededError,
)

from app.services.agent.plan_persistence_service import (
    PlanPersistenceService,
    InvalidStoredPlanError,
    StoredPlanNotFoundError,
    get_plan_persistence_service,
)

from app.services.ai.llm_gateway import (
    AIModelNotConfiguredError,
)

router = APIRouter(
    prefix="/agent",
    tags=["Agent Planning"],
)

# ==========================================
# Exception mapping
# ==========================================

def map_planning_exception(
    exc: Exception,
) -> HTTPException | None:

    if isinstance(
        exc,
        StoredPlanNotFoundError,
    ):

        return HTTPException(
            status_code=404,
            detail="Execution plan not found.",
        )

    if isinstance(
        exc,
        InvalidAgentPlanningRequestError,
    ):

        return HTTPException(
            status_code=422,
            detail="Invalid planning request.",
        )

    if isinstance(
        exc,
        AIModelNotConfiguredError,
    ):

        return HTTPException(
            status_code=409,
            detail=(
                "Configure an AI provider and "
                "model before generating a plan."
            ),
        )

    if isinstance(
        exc,
        PlanningPromptBudgetExceededError,
    ):

        return HTTPException(
            status_code=422,
            detail=(
                "Planning context exceeds the "
                "configured token budget."
            ),
        )

    if isinstance(
        exc,
        InvalidAgentPlanResponseError,
    ):

        return HTTPException(
            status_code=502,
            detail=(
                "Unable to generate a validated "
                "execution plan."
            ),
        )

    if isinstance(
        exc,
        (
            InvalidStoredPlanError,
            InvalidPlanningContextError,
        ),
    ):

        return HTTPException(
            status_code=500,
            detail=(
                "Unable to process execution plan."
            ),
        )

    # Reuse conversation, provider and
    # database exception mapping.

    return map_agent_exception(exc)

# ==========================================
# Transaction management
# ==========================================

@contextmanager
def planning_transaction(
    db: Session,
    *,
    write: bool = False,
):

    try:

        yield

        if write:

            db.commit()

    except Exception as exc:

        db.rollback()

        mapped = map_planning_exception(exc)

        if mapped is None or mapped is exc:

            raise

        raise mapped from exc

# ==========================================
# 1. Generate and save execution plan
# ==========================================

@router.post(
    "/plans",
    response_model=StoredAgentPlanResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_plan(
    payload: AgentPlanRequest,

    db: Session = Depends(get_db),

    current_user: Usermodel = Depends(
        get_current_user
    ),

    planning_service: AgentPlanningService = Depends(
        get_agent_planning_service
    ),

    persistence_service: PlanPersistenceService = Depends(
        get_plan_persistence_service
    ),
) -> StoredAgentPlanResponse:

    with planning_transaction(
        db,
        write=True,
    ):

        generated_plan = (
            await planning_service.generate_plan(
                db,

                user_id=current_user.id,

                conversation_id=(
                    payload.conversation_id
                ),

                task=payload.task,
            )
        )

        response = persistence_service.save_plan(
            db,

            user_id=current_user.id,

            result=generated_plan,
        )

    return response

# ==========================================
# 2. Retrieve execution plan
# ==========================================

@router.get(
    "/plans/{task_id}",
    response_model=StoredAgentPlanResponse,
)
def get_plan(
    task_id: UUID,

    db: Session = Depends(get_db),

    current_user: Usermodel = Depends(
        get_current_user
    ),

    persistence_service: PlanPersistenceService = Depends(
        get_plan_persistence_service
    ),
) -> StoredAgentPlanResponse:

    with planning_transaction(db):

        response = persistence_service.get_plan(
            db,

            user_id=current_user.id,

            task_id=task_id,
        )

    return response

# ==========================================
# 3. List conversation plans
# ==========================================

@router.get(
    "/conversations/{conversation_id}/plans",
    response_model=AgentPlanListResponse,
)
def list_conversation_plans(
    conversation_id: UUID,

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

    persistence_service: PlanPersistenceService = Depends(
        get_plan_persistence_service
    ),
) -> AgentPlanListResponse:

    with planning_transaction(db):

        response = persistence_service.list_plans(
            db,

            user_id=current_user.id,

            conversation_id=conversation_id,

            limit=limit,

            offset=offset,
        )

    return response
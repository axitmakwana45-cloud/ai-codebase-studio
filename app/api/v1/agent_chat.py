from contextlib import contextmanager
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.user import Usermodel
from app.models.agent_message import AgentMessage

from app.schemas.agent_chat import (
    ConversationStatus,
    ConversationCreateRequest,
    ConversationUpdateRequest,
    ConversationResponse,
    ConversationListResponse,
    ConversationDeleteResponse,
    AgentMessageResponse,
    AgentMessageListResponse,
    AgentAskRequest,
    AgentAskResponse,
    AgentTokenUsageResponse,
    ContextAssessmentResponse,
)

from app.schemas.rag import ContextSource

from app.services.agent.conversation_service import (
    ConversationService,
    ConversationNotFoundError,
    ConversationRepositoryNotFoundError,
    ConversationArchivedError,
    ConversationHasActiveTasksError,
    InvalidConversationError,
)

from app.services.agent.message_service import (
    MessageService,
    MessageNotFoundError,
)

from app.services.agent.qa_service import (
    AgentQAService,
    InvalidAgentQARequestError,
    InvalidAgentQAResponseError,
    get_agent_qa_service,
)

from app.services.agent.chat_response_mapper import (
    AgentChatResponseMapper,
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


router = APIRouter(
    prefix="/agent",
    tags=["Agent Chat"],
)


# ==========================================
# Exception mapping
# ==========================================

def map_agent_exception(
    exc: Exception,
) -> HTTPException | None:

    if isinstance(exc, HTTPException):
        return exc

    if isinstance(
        exc,
        ConversationRepositoryNotFoundError,
    ):
        return HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    if isinstance(
        exc,
        ConversationNotFoundError,
    ):
        return HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    if isinstance(exc, MessageNotFoundError):
        return HTTPException(
            status_code=404,
            detail="Message not found.",
        )

    if isinstance(
        exc,
        ConversationArchivedError,
    ):
        return HTTPException(
            status_code=409,
            detail="Conversation is archived.",
        )

    if isinstance(
        exc,
        ConversationHasActiveTasksError,
    ):
        return HTTPException(
            status_code=409,
            detail=(
                "Conversation has queued or "
                "running agent tasks."
            ),
        )

    if isinstance(
        exc,
        (
            InvalidConversationError,
            InvalidAgentQARequestError,
        ),
    ):
        return HTTPException(
            status_code=422,
            detail="Invalid agent request.",
        )

    if isinstance(
        exc,
        AIModelNotConfiguredError,
    ):
        return HTTPException(
            status_code=409,
            detail=(
                "Configure an AI provider and "
                "model before asking a question."
            ),
        )

    if isinstance(
        exc,
        LLMAuthenticationError,
    ):
        return HTTPException(
            status_code=422,
            detail=(
                "AI provider authentication failed. "
                "Check your configured credentials."
            ),
        )

    if isinstance(exc, LLMRateLimitError):
        return HTTPException(
            status_code=429,
            detail="AI provider rate limit exceeded.",
        )

    if isinstance(exc, LLMTimeoutError):
        return HTTPException(
            status_code=504,
            detail="AI provider request timed out.",
        )

    if isinstance(
        exc,
        LLMProviderUnavailableError,
    ):
        return HTTPException(
            status_code=503,
            detail="AI provider is temporarily unavailable.",
        )

    if isinstance(
        exc,
        InvalidAgentQAResponseError,
    ):
        return HTTPException(
            status_code=502,
            detail="Unable to produce a validated answer.",
        )

    if isinstance(exc, LLMProviderError):
        return HTTPException(
            status_code=502,
            detail="AI provider request failed.",
        )

    if isinstance(exc, IntegrityError):
        return HTTPException(
            status_code=409,
            detail="Database conflict. Please try again.",
        )

    # Unexpected exceptions are handled by
    # FastAPI's internal error handler.

    return None


# ==========================================
# Transaction management
# ==========================================

@contextmanager
def agent_transaction(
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

        mapped = map_agent_exception(exc)

        if mapped is None:
            raise

        if mapped is exc:
            raise

        raise mapped from exc


# ==========================================
# Public message metadata
# ==========================================

def build_public_message_metadata(
    metadata: dict | None,
) -> dict | None:

    if not isinstance(metadata, dict):
        return None

    if metadata.get("type") != "codebase_qa":
        return None

    public_metadata = {
        "type": "codebase_qa",
    }

    string_fields = (
        "provider",
        "model",
        "indexed_commit_sha",
        "finish_reason",
        "citation_validation_status",
    )

    integer_fields = (
        "repository_id",
        "available_source_count",
        "cited_source_count",
    )

    boolean_fields = (
        "has_repository_context",
        "context_truncated",
        "revision_filter_applied",
    )

    for field in string_fields:

        value = metadata.get(field)

        if isinstance(value, str) or value is None:

            if field in metadata:
                public_metadata[field] = value

    for field in integer_fields:

        value = metadata.get(field)

        if type(value) is int:
            public_metadata[field] = value

    for field in boolean_fields:

        value = metadata.get(field)

        if type(value) is bool:
            public_metadata[field] = value

    usage = metadata.get("usage")

    if isinstance(usage, dict):

        allowed_usage = {}

        for field in (
            "input_tokens",
            "output_tokens",
            "estimated_input_tokens",
        ):

            value = usage.get(field)

            if (
                type(value) is int
                and value >= 0
            ) or value is None:

                allowed_usage[field] = value

        input_tokens = allowed_usage.get(
            "input_tokens"
        )

        output_tokens = allowed_usage.get(
            "output_tokens"
        )

        allowed_usage["total_tokens"] = (
            input_tokens + output_tokens
            if input_tokens is not None
            and output_tokens is not None
            else None
        )

        public_metadata["usage"] = allowed_usage

    assessment = metadata.get(
        "context_assessment"
    )

    if isinstance(assessment, dict):

        from pydantic import ValidationError

        try:

            validated = (
                ContextAssessmentResponse
                .model_validate(assessment)
            )

            public_metadata["context_assessment"] = (
                validated.model_dump(mode="json")
            )

        except ValidationError:

            pass

    for field in (
        "available_sources",
        "cited_sources",
    ):

        sources = metadata.get(field)

        if not isinstance(sources, list):
            continue

        validated_sources = []

        for source in sources:

            from pydantic import ValidationError

            try:

                validated = ContextSource.model_validate(
                    source
                )

                validated_sources.append(
                    validated.model_dump(mode="json")
                )

            except ValidationError:

                continue

        public_metadata[field] = validated_sources

    cited_ids = metadata.get(
        "cited_source_ids"
    )

    if isinstance(cited_ids, list):

        public_metadata["cited_source_ids"] = [
            source_id
            for source_id in cited_ids
            if isinstance(source_id, str)
        ]

    return public_metadata


# ==========================================
# Public message response mapper
# ==========================================

def map_public_message(
    message: AgentMessage,
) -> AgentMessageResponse:

    return AgentMessageResponse.model_validate({
        "id": message.id,

        "conversation_id": (
            message.conversation_id
        ),

        "role": message.role,

        "content": message.content,

        "message_metadata": (
            build_public_message_metadata(
                message.message_metadata
            )
            if message.role == "assistant"
            else None
        ),

        "created_at": message.created_at,
    })


# ==========================================
# 1. Create conversation
# ==========================================

@router.post(
    "/conversations",
    response_model=ConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_conversation(
    payload: ConversationCreateRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationResponse:

    with agent_transaction(db, write=True):

        conversation = (
            ConversationService.create_conversation(
                db,
                user_id=current_user.id,
                repository_id=payload.repository_id,
                title=payload.title,
            )
        )

        result = ConversationResponse.model_validate(
            conversation
        )

    return result


# ==========================================
# 2. List conversations
# ==========================================

@router.get(
    "/conversations",
    response_model=ConversationListResponse,
)
def list_conversations(
    repository_id: int = Query(..., gt=0),

    conversation_status: ConversationStatus | None = Query(
        default=None,
        alias="status",
    ),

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
) -> ConversationListResponse:

    with agent_transaction(db):

        conversations = (
            ConversationService.list_conversations(
                db,
                user_id=current_user.id,
                repository_id=repository_id,
                status=conversation_status,
                limit=limit,
                offset=offset,
            )
        )

        items = [
            ConversationResponse.model_validate(
                conversation
            )
            for conversation in conversations
        ]

        result = ConversationListResponse(
            items=items,
            limit=limit,
            offset=offset,
            count=len(items),
        )

    return result


# ==========================================
# 3. Get conversation
# ==========================================

@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
)
def get_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationResponse:

    with agent_transaction(db):

        conversation = (
            ConversationService.get_conversation(
                db,
                user_id=current_user.id,
                conversation_id=conversation_id,
            )
        )

        result = ConversationResponse.model_validate(
            conversation
        )

    return result


# ==========================================
# 4. Rename conversation
# ==========================================

@router.patch(
    "/conversations/{conversation_id}",
    response_model=ConversationResponse,
)
def update_conversation(
    conversation_id: UUID,
    payload: ConversationUpdateRequest,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationResponse:

    with agent_transaction(db, write=True):

        conversation = (
            ConversationService
            .update_conversation_title(
                db,
                user_id=current_user.id,
                conversation_id=conversation_id,
                title=payload.title,
            )
        )

        result = ConversationResponse.model_validate(
            conversation
        )

    return result


# ==========================================
# 5. Archive conversation
# ==========================================

@router.post(
    "/conversations/{conversation_id}/archive",
    response_model=ConversationResponse,
)
def archive_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationResponse:

    with agent_transaction(db, write=True):

        conversation = (
            ConversationService.archive_conversation(
                db,
                user_id=current_user.id,
                conversation_id=conversation_id,
            )
        )

        result = ConversationResponse.model_validate(
            conversation
        )

    return result


# ==========================================
# 6. Restore conversation
# ==========================================

@router.post(
    "/conversations/{conversation_id}/restore",
    response_model=ConversationResponse,
)
def restore_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationResponse:

    with agent_transaction(db, write=True):

        conversation = (
            ConversationService.restore_conversation(
                db,
                user_id=current_user.id,
                conversation_id=conversation_id,
            )
        )

        result = ConversationResponse.model_validate(
            conversation
        )

    return result


# ==========================================
# 7. Delete conversation
# ==========================================

@router.delete(
    "/conversations/{conversation_id}",
    response_model=ConversationDeleteResponse,
)
def delete_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: Usermodel = Depends(
        get_current_user
    ),
) -> ConversationDeleteResponse:

    with agent_transaction(db, write=True):

        deleted = (
            ConversationService.delete_conversation(
                db,
                user_id=current_user.id,
                conversation_id=conversation_id,
            )
        )

        if not deleted:

            raise HTTPException(
                status_code=404,
                detail="Conversation not found.",
            )

        result = ConversationDeleteResponse(
            conversation_id=conversation_id,
            deleted=True,
        )

    return result


# ==========================================
# 8. List public conversation messages
# ==========================================

@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=AgentMessageListResponse,
)
def list_conversation_messages(
    conversation_id: UUID,

    limit: int = Query(
        default=50,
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
) -> AgentMessageListResponse:

    with agent_transaction(db):

        # Validate conversation and repository
        # ownership before reading any messages.

        ConversationService.get_conversation(
            db,
            user_id=current_user.id,
            conversation_id=conversation_id,
        )

        # Public chat history must not expose
        # internal system prompts or tool messages.

        statement = (
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id
                == conversation_id,

                AgentMessage.role.in_(
                    ("user", "assistant")
                ),
            )
            .order_by(
                AgentMessage.created_at.asc(),
                AgentMessage.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        messages = list(
            db.scalars(statement).all()
        )

        items = [
            map_public_message(message)
            for message in messages
        ]

        result = AgentMessageListResponse(
            items=items,
            limit=limit,
            offset=offset,
            count=len(items),
        )

    return result


# ==========================================
# 9. Ask repository question
# ==========================================

@router.post(
    "/conversations/{conversation_id}/ask",
    response_model=AgentAskResponse,
    status_code=status.HTTP_200_OK,
)
async def ask_repository_question(
    conversation_id: UUID,
    payload: AgentAskRequest,

    db: Session = Depends(get_db),

    current_user: Usermodel = Depends(
        get_current_user
    ),

    qa_service: AgentQAService = Depends(
        get_agent_qa_service
    ),
) -> AgentAskResponse:

    with agent_transaction(db, write=True):

        result = await qa_service.ask(
            db,
            user_id=current_user.id,
            conversation_id=conversation_id,
            question=payload.question,
        )

        response = (
            AgentChatResponseMapper.map_ask_response(
                result
            )
        )

    return response
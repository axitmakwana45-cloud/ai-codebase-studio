import json

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_message import AgentMessage
from app.services.agent.conversation_service import (
    ConversationService,
)

class MessageServiceError(Exception):
    """Base exception for message service errors."""


class MessageNotFoundError(MessageServiceError):
    """Message does not exist or is not accessible."""


class InvalidMessageError(MessageServiceError):
    """Invalid message input."""


class MessageService:
    """
    Manages persistent agent conversation messages.

    Responsibilities:
    - Store conversation messages.
    - Retrieve individual messages.
    - Retrieve paginated message history.
    - Retrieve recent messages for agent memory.
    - Validate conversation ownership.
    - Prevent writes to archived conversations.

    This service never commits or rolls back transactions.
    """

    VALID_ROLES = frozenset({
        "system",
        "user",
        "assistant",
        "tool",
    })

    MAX_CONTENT_LENGTH = 100_000
    MAX_METADATA_BYTES = 65_536

    DEFAULT_PAGE_SIZE = 50
    MAX_PAGE_SIZE = 100

    DEFAULT_RECENT_LIMIT = 20


    @classmethod
    def _validate_role(
        cls,
        role: str,
    ) -> str:

        if not isinstance(role, str):
            raise InvalidMessageError(
                "Message role must be a string."
            )

        role = role.strip().lower()

        if role not in cls.VALID_ROLES:
            raise InvalidMessageError(
                "Invalid message role."
            )

        return role

    @classmethod
    def _validate_content(
        cls,
        content: str,
    ) -> str:

        if not isinstance(content, str):
            raise InvalidMessageError(
                "Message content must be a string."
            )

        if not content.strip():
            raise InvalidMessageError(
                "Message content must not be empty."
            )

        if len(content) > cls.MAX_CONTENT_LENGTH:
            raise InvalidMessageError(
                "Message content exceeds maximum length."
            )

        if "\x00" in content:
            raise InvalidMessageError(
                "Message content contains invalid characters."
            )

        # Preserve original whitespace and code indentation.
        return content

    @classmethod
    def _validate_metadata(
        cls,
        metadata: dict[str, Any] | None,
    ) -> dict[str, Any] | None:

        if metadata is None:
            return None

        if not isinstance(metadata, dict):
            raise InvalidMessageError(
                "Message metadata must be a dictionary."
            )

        try:
            serialized = json.dumps(
                metadata,
                ensure_ascii=False,
                allow_nan=False,
            )

            size = len(serialized.encode("utf-8"))

        except (
            TypeError,
            ValueError,
            OverflowError,
            RecursionError,
        ) as exc:
            raise InvalidMessageError(
                "Message metadata must be JSON serializable."
            ) from exc

        if size > cls.MAX_METADATA_BYTES:
            raise InvalidMessageError(
                "Message metadata exceeds maximum size."
            )

        # Return an independent JSON-compatible copy.
        return json.loads(serialized)

    @classmethod
    def _validate_pagination(
        cls,
        *,
        limit: int,
        offset: int,
    ) -> None:

        if (
            type(limit) is not int
            or not 1 <= limit <= cls.MAX_PAGE_SIZE
        ):
            raise InvalidMessageError(
                f"Limit must be between 1 and "
                f"{cls.MAX_PAGE_SIZE}."
            )

        if type(offset) is not int or offset < 0:
            raise InvalidMessageError(
                "Offset must be a non-negative integer."
            )



    @classmethod
    def add_message(
        cls,
        db : Session,
        *,
        user_id : int,
        conversation_id : UUID,
        role : str,
        content : str,
        metadata : dict[str,Any] | None = None
    ) -> AgentMessage:

        """
        Add a message to an owned active conversation.

        The conversation row is locked to serialize
        message insertion with archive and delete operations.
        """

        role = cls._validate_role(role)
        content = cls._validate_content(content)
        metadata = cls._validate_metadata(metadata)

        conversation = (
            ConversationService.get_active_conversation(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
                for_update=True,
            )
        )

        now = datetime.now(timezone.utc)

        message = AgentMessage(
            conversation_id=conversation.id,
            role = role,
            content=content,
            message_metadata = metadata,
            created_at = now
        )

        conversation.updated_at = now

        db.add(message)
        db.flush()
        db.refresh(message)

        return message

    # ==========================================
    # Add user message
    # ==========================================

    @classmethod
    def add_user_message(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        content: str,
    ) -> AgentMessage:

        return cls.add_message(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            role="user",
            content=content,
        )

    # ==========================================
    # Add assistant message
    # ==========================================

    @classmethod
    def add_assistant_message(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> AgentMessage:

        return cls.add_message(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            role="assistant",
            content=content,
            metadata=metadata,
        )

    # ==========================================
    # Retrieve individual message
    # ==========================================

    @classmethod
    def get_message(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        message_id: UUID,
    ) -> AgentMessage:

        ConversationService.get_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        message = db.scalar(
            select(AgentMessage).where(
                AgentMessage.id == message_id,
                AgentMessage.conversation_id
                == conversation_id,
            )
        )

        if message is None:
            raise MessageNotFoundError(
                "Message not found."
            )

        return message

    # ==========================================
    # List conversation messages
    # ==========================================

    @classmethod
    def list_messages(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[AgentMessage]:

        """
        Return paginated messages from oldest to newest.

        Archived conversation history remains readable.
        """

        cls._validate_pagination(
            limit=limit,
            offset=offset,
        )

        ConversationService.get_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        statement = (
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id
                == conversation_id,
            )
            .order_by(
                AgentMessage.created_at.asc(),
                AgentMessage.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        return list(db.scalars(statement).all())

    # ==========================================
    # Retrieve recent messages
    # ==========================================

    @classmethod
    def get_recent_messages(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        limit: int = DEFAULT_RECENT_LIMIT,
    ) -> list[AgentMessage]:

        """
        Retrieve the most recent N messages and return
        them in chronological order.

        Used by the future short-term memory service.
        """

        cls._validate_pagination(
            limit=limit,
            offset=0,
        )

        ConversationService.get_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        statement = (
            select(AgentMessage)
            .where(
                AgentMessage.conversation_id
                == conversation_id,
            )
            .order_by(
                AgentMessage.created_at.desc(),
                AgentMessage.id.desc(),
            )
            .limit(limit)
        )

        messages = list(
            db.scalars(statement).all()
        )

        messages.reverse()

        return messages


# ==========================================
# Service factory
# ==========================================

def get_message_service() -> MessageService:
    return MessageService()
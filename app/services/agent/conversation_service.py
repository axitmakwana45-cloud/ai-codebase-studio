from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.agent_conversation import AgentConversation
from app.models.repository import Repository

from app.models.agent_task import AgentTask
# ==========================================
# Conversation exceptions
# ==========================================

class ConversationServiceError(Exception):
    """Base exception for conversation service errors."""


class ConversationNotFoundError(ConversationServiceError):
    """Conversation does not exist or is not accessible."""


class ConversationRepositoryNotFoundError(ConversationServiceError):
    """Repository does not exist or is not accessible."""


class InvalidConversationError(ConversationServiceError):
    """Invalid conversation input."""


class ConversationArchivedError(ConversationServiceError):
    """Conversation is archived and cannot accept new messages."""

class ConversationHasActiveTasksError(
    ConversationServiceError
):
    """Conversation has queued or running agent tasks."""


# ==========================================
# Conversation service
# ==========================================

class ConversationService:
    """
    Manages repository-specific agent conversations.

    Responsibilities:
    - Create conversations.
    - Retrieve owned conversations.
    - List repository conversations.
    - Update conversation titles.
    - Archive and restore conversations.
    - Enforce user and repository ownership.

    This service never commits or rolls back transactions.
    """

    DEFAULT_TITLE = "New conversation"
    MAX_TITLE_LENGTH = 255

    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 100

    ACTIVE_STATUS = "active"
    ARCHIVED_STATUS = "archived"

    VALID_STATUSES = frozenset({
        ACTIVE_STATUS,
        ARCHIVED_STATUS,
    })

    # ==========================================
    # Validation helpers
    # ==========================================

    @staticmethod
    def _validate_repository_id(
        repository_id: int,
    ) -> None:

        if repository_id <= 0:
            raise InvalidConversationError(
                "Invalid repository ID."
            )

    @classmethod
    def _validate_title(
        cls,
        title: str,
    ) -> str:

        if not isinstance(title, str):
            raise InvalidConversationError(
                "Conversation title must be a string."
            )

        title = title.strip()

        if not title:
            raise InvalidConversationError(
                "Conversation title must not be empty."
            )

        if len(title) > cls.MAX_TITLE_LENGTH:
            raise InvalidConversationError(
                "Conversation title must not exceed "
                f"{cls.MAX_TITLE_LENGTH} characters."
            )

        return title

    @classmethod
    def _validate_pagination(
        cls,
        *,
        limit: int,
        offset: int,
    ) -> None:

        if not 1 <= limit <= cls.MAX_PAGE_SIZE:
            raise InvalidConversationError(
                f"Limit must be between 1 and "
                f"{cls.MAX_PAGE_SIZE}."
            )

        if offset < 0:
            raise InvalidConversationError(
                "Offset must not be negative."
            )

    @classmethod
    def _validate_status(
        cls,
        status: str,
    ) -> None:

        if status not in cls.VALID_STATUSES:
            raise InvalidConversationError(
                f"Invalid conversation status: '{status}'."
            )

    # ==========================================
    # Repository authorization
    # ==========================================

    @classmethod
    def _get_owned_repository(
        cls,
        db: Session,
        *,
        user_id: int,
        repository_id: int,
    ) -> Repository:

        cls._validate_repository_id(repository_id)

        repository = db.scalar(
            select(Repository).where(
                Repository.id == repository_id,
                Repository.user_id == user_id,
            )
        )

        if repository is None:
            raise ConversationRepositoryNotFoundError(
                "Repository not found."
            )

        return repository

    # ==========================================
    # Internal conversation lookup
    # ==========================================

    @staticmethod
    def _get_owned_conversation(
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        for_update: bool = False,
    ) -> AgentConversation:

        statement = (
            select(AgentConversation)
            .join(
                Repository,
                Repository.id
                == AgentConversation.repository_id,
            )
            .where(
                AgentConversation.id == conversation_id,
                AgentConversation.user_id == user_id,
                Repository.user_id == user_id,
            )
        )

        if for_update:
            statement = (
                statement
                .with_for_update(of=AgentConversation)
                .execution_options(populate_existing=True)
            )

        conversation = db.scalar(statement)

        if conversation is None:
            raise ConversationNotFoundError(
                "Conversation not found."
            )

        return conversation

    # ==========================================
    # Create conversation
    # ==========================================

    @classmethod
    def create_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        repository_id: int,
        title: str = DEFAULT_TITLE,
    ) -> AgentConversation:

        """
        Create an active conversation for an owned repository.
        """

        title = cls._validate_title(title)

        cls._get_owned_repository(
            db,
            user_id=user_id,
            repository_id=repository_id,
        )

        conversation = AgentConversation(
            user_id=user_id,
            repository_id=repository_id,
            title=title,
            status=cls.ACTIVE_STATUS,
        )

        db.add(conversation)
        db.flush()
        db.refresh(conversation)

        return conversation

    # ==========================================
    # Get conversation
    # ==========================================

    @classmethod
    def get_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
    ) -> AgentConversation:

        """
        Retrieve a conversation owned by the user.

        Both active and archived conversations are readable.
        """

        return cls._get_owned_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
        )

    # ==========================================
    # Get active conversation
    # ==========================================

    @classmethod
    def get_active_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        for_update: bool = False,
    ) -> AgentConversation:

        """
        Retrieve an active conversation.

        Used by future message and Q&A services.
        """

        conversation = cls._get_owned_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            for_update=for_update,
        )

        if conversation.status != cls.ACTIVE_STATUS:
            raise ConversationArchivedError(
                "Conversation is archived."
            )

        return conversation

    # ==========================================
    # List conversations
    # ==========================================

    @classmethod
    def list_conversations(
        cls,
        db: Session,
        *,
        user_id: int,
        repository_id: int,
        status: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        offset: int = 0,
    ) -> list[AgentConversation]:

        """
        List conversations for an owned repository.

        When status is None, return both active and
        archived conversations.

        Most recently updated conversations appear first.
        """

        cls._validate_pagination(
            limit=limit,
            offset=offset,
        )

        if status is not None:
            cls._validate_status(status)

        cls._get_owned_repository(
            db,
            user_id=user_id,
            repository_id=repository_id,
        )

        statement = (
            select(AgentConversation)
            .join(
                Repository,
                Repository.id
                == AgentConversation.repository_id,
            )
            .where(
                AgentConversation.user_id == user_id,
                AgentConversation.repository_id
                == repository_id,
                Repository.user_id == user_id,
            )
        )

        if status is not None:
            statement = statement.where(
                AgentConversation.status == status
            )

        statement = (
            statement
            .order_by(
                AgentConversation.updated_at.desc(),
                AgentConversation.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        return list(
            db.scalars(statement).all()
        )

    # ==========================================
    # Update conversation title
    # ==========================================

    @classmethod
    def update_conversation_title(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        title: str,
    ) -> AgentConversation:

        """
        Rename an owned conversation.

        Archived conversations can also be renamed.
        """

        title = cls._validate_title(title)

        conversation = cls._get_owned_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            for_update=True,
        )

        if conversation.title != title:
            conversation.title = title

            db.flush()
            db.refresh(conversation)

        return conversation

    # ==========================================
    # Internal status transition
    # ==========================================

    @classmethod
    def _set_conversation_status(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        status: str,
    ) -> AgentConversation:

        cls._validate_status(status)

        conversation = cls._get_owned_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            for_update=True,
        )

        if conversation.status != status:
            conversation.status = status

            db.flush()
            db.refresh(conversation)

        return conversation

    # ==========================================
    # Archive conversation
    # ==========================================

    @classmethod
    def archive_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
    ) -> AgentConversation:

        """
        Archive a conversation without deleting its history.

        This operation is idempotent.
        """

        return cls._set_conversation_status(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            status=cls.ARCHIVED_STATUS,
        )

    # ==========================================
    # Restore conversation
    # ==========================================

    @classmethod
    def restore_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
    ) -> AgentConversation:

        """
        Restore an archived conversation.

        This operation is idempotent.
        """

        return cls._set_conversation_status(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            status=cls.ACTIVE_STATUS,
        )

        # ==========================================
    # Delete conversation
    # ==========================================

    @classmethod
    def delete_conversation(
        cls,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
    ) -> bool:

        """
        Permanently delete an owned conversation.

        - Conversation messages are deleted.
        - Associated agent tasks are preserved.
        - Task conversation_id becomes NULL.
        - Deletion is blocked when active tasks exist.

        This method never commits or rolls back.
        """

        conversation = cls._get_owned_conversation(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            for_update=True,
        )

        active_task_id = db.scalar(
            select(AgentTask.id)
            .where(
                AgentTask.conversation_id == conversation_id,
                AgentTask.status.in_(
                    ("queued", "running")
                ),
            )
            .limit(1)
        )

        if active_task_id is not None:
            raise ConversationHasActiveTasksError(
                "Cannot delete a conversation with "
                "queued or running agent tasks."
            )

        db.delete(conversation)
        db.flush()

        return True


# ==========================================
# Service factory
# ==========================================

def get_conversation_service() -> ConversationService:
    return ConversationService()
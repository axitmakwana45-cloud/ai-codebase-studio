from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.services.agent.message_service import (MessageService)
from app.services.ai.providers.base import LLMMessage

class MemoryServiceError(Exception):
    """Base exception for memory service errors."""

class InvalidMemoryConfigurationError(MemoryServiceError):
    """Invalid memory configuration"""


# ==========================================
# Memory configuration
# ==========================================

@dataclass(frozen=True, slots=True)
class MemoryConfig:

    max_messages: int = 20
    max_tokens: int = 4000

    def __post_init__(self):

        if (
            type(self.max_messages) is not int
            or not 1 <= self.max_messages <= 100
        ):
            raise InvalidMemoryConfigurationError(
                "max_messages must be between 1 and 100."
            )

        if (
            type(self.max_tokens) is not int
            or not 1 <= self.max_tokens <= 100_000
        ):
            raise InvalidMemoryConfigurationError(
                "max_tokens must be between 1 and 100000."
            )
# ==========================================
# Memory result
# ==========================================

@dataclass(frozen=True, slots=True)
class MemoryContext:

    conversation_id: UUID

    messages: tuple[LLMMessage, ...]

    message_count: int

    estimated_tokens: int

    truncated: bool


# ==========================================
# Short-term memory service
# ==========================================

class ShortTermMemoryService:
    """
    Builds bounded conversation history for LLM requests.

    Responsibilities:
    - Retrieve recent conversation messages.
    - Preserve chronological ordering.
    - Apply message and estimated token limits.
    - Convert history into LLMMessage objects.
    - Prevent cross-conversation access.

    This service is read-only.
    It never commits or rolls back transactions.
    """

    SUPPORTED_ROLES = frozenset({
        "user",
        "assistant",
    })

    MESSAGE_TOKEN_OVERHEAD = 4

    MAX_HISTORY_SCAN = 100

    def __init__(
        self,
        config: MemoryConfig | None = None,
    ):
        self.config = (
            config if config is not None
            else MemoryConfig()
        )

    # ==========================================
    # Token estimation
    # ==========================================

    @staticmethod
    def estimate_tokens(content: str) -> int:
        """
        Estimate tokens using UTF-8 byte length.

        This is a provider-independent approximation,
        not an exact tokenizer.
        """

        if not content:
            return 0

        byte_length = len(
            content.encode("utf-8")
        )

        return max(
            1,
            (byte_length + 2) // 3,
        )

    @classmethod
    def estimate_message_tokens(
        cls,
        message: LLMMessage,
    ) -> int:

        return (
            cls.estimate_tokens(message.content)
            + cls.MESSAGE_TOKEN_OVERHEAD
        )

    # ==========================================
    # Build memory context
    # ==========================================

    def build_memory(
        self,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        exclude_message_id: UUID | None = None,
    ) -> MemoryContext:

        """
        Build recent conversation history.

        The newest eligible messages receive priority.
        Selected messages are returned chronologically.

        exclude_message_id prevents the current user
        question from appearing twice in the LLM request.
        """

        history = MessageService.get_recent_messages(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            limit=self.MAX_HISTORY_SCAN,
        )

        eligible_messages = [
            message
            for message in history
            if (
                message.role in self.SUPPORTED_ROLES
                and message.id != exclude_message_id
            )
        ]

        selected_messages: list[LLMMessage] = []

        total_tokens = 0

        truncated = (
            len(history) == self.MAX_HISTORY_SCAN
        )

        # Process newest messages first.
        for message in reversed(eligible_messages):

            if (
                len(selected_messages)
                >= self.config.max_messages
            ):
                truncated = True
                break

            llm_message = LLMMessage(
                role=message.role,
                content=message.content,
            )

            message_tokens = (
                self.estimate_message_tokens(
                    llm_message
                )
            )

            if (
                total_tokens + message_tokens
                > self.config.max_tokens
            ):
                truncated = True
                break

            selected_messages.append(llm_message)

            total_tokens += message_tokens

        # Avoid starting history with an orphaned
        # assistant response after truncation.
        while (
            selected_messages
            and selected_messages[-1].role
            == "assistant"
        ):
            removed = selected_messages.pop()

            total_tokens -= (
                self.estimate_message_tokens(
                    removed
                )
            )

            truncated = True

        # Restore chronological order.
        selected_messages.reverse()

        return MemoryContext(
            conversation_id=conversation_id,
            messages=tuple(selected_messages),
            message_count=len(selected_messages),
            estimated_tokens=total_tokens,
            truncated=truncated,
        )


# ==========================================
# Service factory
# ==========================================

def get_memory_service() -> ShortTermMemoryService:
    return ShortTermMemoryService()
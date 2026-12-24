from dataclasses import dataclass
from uuid import UUID

from app.core.settings import get_settings

from app.schemas.rag import ContextSource

from app.services.agent.memory_service import (
    ShortTermMemoryService,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalResult,
)

from app.services.ai.providers.base import (
    LLMMessage,
)

# ==========================================
# Exceptions
# ==========================================

class AgentContextError(Exception):
    """Base exception for agent context errors."""

class InvalidAgentContextConfigError(AgentContextError):
    """Invalid context configuration."""

class InvalidAgentContextError(AgentContextError):
    """Invalid retrieval or conversation context."""

class AgentContextBudgetExceededError(AgentContextError):
    """Required context exceeds the token budget."""

# ==========================================
# Configuration
# ==========================================

@dataclass(frozen=True, slots=True)
class AgentContextConfig:

    max_total_tokens: int = 16000

    output_reserve_tokens: int = 2048

    system_reserve_tokens: int = 1500

    max_memory_tokens: int = 4000

    max_code_tokens: int = 10000

    max_memory_messages: int = 20

    def __post_init__(self):

        positive_fields = (
            "max_total_tokens",
            "output_reserve_tokens",
            "system_reserve_tokens",
            "max_code_tokens",
            "max_memory_messages",
        )

        for field_name in positive_fields:

            value = getattr(self, field_name)

            if type(value) is not int or value <= 0:

                raise InvalidAgentContextConfigError(
                    f"{field_name} must be a positive integer."
                )

        if (
            type(self.max_memory_tokens) is not int
            or self.max_memory_tokens < 0
        ):

            raise InvalidAgentContextConfigError(
                "max_memory_tokens must be non-negative."
            )

        reserved_tokens = (
            self.output_reserve_tokens
            + self.system_reserve_tokens
        )

        if reserved_tokens >= self.max_total_tokens:

            raise InvalidAgentContextConfigError(
                "Reserved tokens must be smaller "
                "than the total token budget."
            )

    @property
    def available_input_tokens(self) -> int:

        return (
            self.max_total_tokens
            - self.output_reserve_tokens
            - self.system_reserve_tokens
        )

# ==========================================
# Agent context result
# ==========================================

@dataclass(frozen=True, slots=True)
class AgentContext:

    conversation_id: UUID

    repository_id: int

    indexed_commit_sha: str

    revision_filter_applied: bool

    question: str

    retrieval_query: str

    memory_messages: tuple[LLMMessage, ...]

    repository_context: str

    sources: tuple[ContextSource, ...]

    question_tokens: int

    memory_tokens: int

    repository_tokens: int

    system_reserve_tokens: int

    output_reserve_tokens: int

    max_total_tokens: int

    memory_truncated: bool

    repository_context_truncated: bool

    @property
    def has_repository_context(self) -> bool:

        return bool(
            self.repository_context.strip()
            and self.sources
        )

    @property
    def source_count(self) -> int:

        return len(self.sources)

    @property
    def memory_message_count(self) -> int:

        return len(self.memory_messages)

    @property
    def estimated_input_tokens(self) -> int:

        return (
            self.question_tokens
            + self.memory_tokens
            + self.repository_tokens
            + self.system_reserve_tokens
        )

    @property
    def estimated_total_tokens(self) -> int:

        return (
            self.estimated_input_tokens
            + self.output_reserve_tokens
        )

    @property
    def remaining_tokens(self) -> int:

        return (
            self.max_total_tokens
            - self.estimated_total_tokens
        )

    @property
    def context_truncated(self) -> bool:

        return (
            self.memory_truncated
            or self.repository_context_truncated
        )


# ==========================================
# Agent Context Builder
# ==========================================

class AgentContextBuilder:
    """
    Combine repository context and conversation memory
    within a configurable estimated token budget.

    This service is independent of the database
    and does not call an LLM.
    """

    SUPPORTED_MEMORY_ROLES = frozenset({
        "user",
        "assistant",
    })

    MESSAGE_TOKEN_OVERHEAD = 4

    def __init__(
        self,
        config: AgentContextConfig | None = None,
    ):

        self.config = (
            config
            if config is not None
            else AgentContextConfig()
        )

    # ==========================================
    # Token estimation
    # ==========================================

    @staticmethod
    def estimate_tokens(content: str) -> int:

        return ShortTermMemoryService.estimate_tokens(
            content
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
    # Retrieval validation
    # ==========================================

    @staticmethod
    def _validate_retrieval(
        retrieval: AgentRetrievalResult,
    ) -> None:

        if not isinstance(
            retrieval,
            AgentRetrievalResult,
        ):

            raise InvalidAgentContextError(
                "Invalid retrieval result."
            )

        if (
            type(retrieval.repository_id) is not int
            or retrieval.repository_id <= 0
        ):

            raise InvalidAgentContextError(
                "Invalid repository ID."
            )

        if (
            not isinstance(retrieval.question, str)
            or not retrieval.question.strip()
            or "\x00" in retrieval.question
        ):

            raise InvalidAgentContextError(
                "Invalid user question."
            )

        if (
            retrieval.memory.conversation_id
            != retrieval.conversation_id
        ):

            raise InvalidAgentContextError(
                "Memory belongs to another conversation."
            )

        if (
            not isinstance(
                retrieval.indexed_commit_sha,
                str,
            )
            or not retrieval.indexed_commit_sha.strip()
        ):

            raise InvalidAgentContextError(
                "Indexed revision is missing."
            )

        context = retrieval.context

        if (
            context.chunks_included
            != len(context.sources)
        ):

            raise InvalidAgentContextError(
                "Repository source count is inconsistent."
            )

        if bool(context.context.strip()) != bool(
            context.sources
        ):

            raise InvalidAgentContextError(
                "Repository context and sources "
                "are inconsistent."
            )

        source_ids = set()
        chunk_ids = set()

        for source in context.sources:

            if source.source_id in source_ids:

                raise InvalidAgentContextError(
                    "Duplicate source ID."
                )

            if source.chunk_id in chunk_ids:

                raise InvalidAgentContextError(
                    "Duplicate source chunk."
                )

            if source.end_line < source.start_line:

                raise InvalidAgentContextError(
                    "Invalid source line range."
                )

            if (
                retrieval.revision_filter_applied
                and source.commit_sha
                != retrieval.indexed_commit_sha
            ):

                raise InvalidAgentContextError(
                    "Source revision does not match "
                    "the indexed revision."
                )

            source_ids.add(source.source_id)
            chunk_ids.add(source.chunk_id)


        # ==========================================
    # Repository context selection
    # ==========================================

    def _select_repository_context(
        self,
        retrieval: AgentRetrievalResult,
        *,
        available_tokens: int,
    ) -> tuple[
        str,
        tuple[ContextSource, ...],
        int,
        bool,
    ]:

        context = retrieval.context

        if not context.context.strip():

            return (
                "",
                (),
                0,
                context.context_truncated,
            )

        repository_budget = min(
            available_tokens,
            self.config.max_code_tokens,
        )

        repository_tokens = (
            self.estimate_tokens(context.context)
            + self.MESSAGE_TOKEN_OVERHEAD
        )

        if repository_tokens > repository_budget:

            # Never cut a formatted source in half.
            # Omit the context and its references together.

            return (
                "",
                (),
                0,
                True,
            )

        sources = tuple(
            source.model_copy(deep=True)
            for source in context.sources
        )

        return (
            context.context,
            sources,
            repository_tokens,
            context.context_truncated,
        )

        # ==========================================
    # Conversation memory selection
    # ==========================================

    def _select_memory(
        self,
        retrieval: AgentRetrievalResult,
        *,
        available_tokens: int,
    ) -> tuple[
        tuple[LLMMessage, ...],
        int,
        bool,
    ]:

        memory_budget = min(
            available_tokens,
            self.config.max_memory_tokens,
        )

        history = retrieval.memory.messages

        selected_messages: list[LLMMessage] = []

        total_tokens = 0

        truncated = retrieval.memory.truncated

        # Process newest messages first.

        for message in reversed(history):

            if (
                message.role
                not in self.SUPPORTED_MEMORY_ROLES
            ):

                truncated = True

                continue

            if (
                len(selected_messages)
                >= self.config.max_memory_messages
            ):

                truncated = True

                break

            message_tokens = (
                self.estimate_message_tokens(message)
            )

            if (
                total_tokens + message_tokens
                > memory_budget
            ):

                truncated = True

                break

            selected_messages.append(message)

            total_tokens += message_tokens

        # Avoid starting history with an assistant
        # message whose preceding user message was removed.

        while (
            selected_messages
            and selected_messages[-1].role
            == "assistant"
        ):

            removed = selected_messages.pop()

            total_tokens -= (
                self.estimate_message_tokens(removed)
            )

            truncated = True

        # Restore chronological order.

        selected_messages.reverse()

        return (
            tuple(selected_messages),
            total_tokens,
            truncated,
        )

        # ==========================================
    # Build final agent context
    # ==========================================

    def build(
        self,
        retrieval: AgentRetrievalResult,
    ) -> AgentContext:

        # 1. Validate retrieval result.

        self._validate_retrieval(retrieval)

        # 2. Calculate required question tokens.

        question = retrieval.question.strip()

        question_tokens = (
            self.estimate_tokens(question)
            + self.MESSAGE_TOKEN_OVERHEAD
        )

        available_tokens = (
            self.config.available_input_tokens
        )

        if question_tokens > available_tokens:

            raise AgentContextBudgetExceededError(
                "User question exceeds the available "
                "context token budget."
            )

        remaining_tokens = (
            available_tokens - question_tokens
        )

        # 3. Prioritize repository context.

        (
            repository_context,
            sources,
            repository_tokens,
            repository_truncated,
        ) = self._select_repository_context(
            retrieval,
            available_tokens=remaining_tokens,
        )

        remaining_tokens -= repository_tokens

        # 4. Allocate remaining tokens to memory.

        (
            memory_messages,
            memory_tokens,
            memory_truncated,
        ) = self._select_memory(
            retrieval,
            available_tokens=remaining_tokens,
        )

        # 5. Return structured agent context.

        return AgentContext(
            conversation_id=retrieval.conversation_id,

            repository_id=retrieval.repository_id,

            indexed_commit_sha=(
                retrieval.indexed_commit_sha
            ),

            revision_filter_applied=(
                retrieval.revision_filter_applied
            ),

            question=question,

            retrieval_query=(
                retrieval.retrieval_query
            ),

            memory_messages=memory_messages,

            repository_context=repository_context,

            sources=sources,

            question_tokens=question_tokens,

            memory_tokens=memory_tokens,

            repository_tokens=repository_tokens,

            system_reserve_tokens=(
                self.config.system_reserve_tokens
            ),

            output_reserve_tokens=(
                self.config.output_reserve_tokens
            ),

            max_total_tokens=(
                self.config.max_total_tokens
            ),

            memory_truncated=memory_truncated,

            repository_context_truncated=(
                repository_truncated
            ),
        )

# ==========================================
# Service factory
# ==========================================

def get_agent_context_builder() -> AgentContextBuilder:

    settings = get_settings()

    config = AgentContextConfig(
        max_total_tokens=(
            settings.AGENT_CONTEXT_MAX_TOKENS
        ),

        output_reserve_tokens=(
            settings.AGENT_CONTEXT_OUTPUT_RESERVE
        ),

        system_reserve_tokens=(
            settings.AGENT_CONTEXT_SYSTEM_RESERVE
        ),

        max_memory_tokens=(
            settings.AGENT_CONTEXT_MAX_MEMORY_TOKENS
        ),

        max_code_tokens=(
            settings.AGENT_CONTEXT_MAX_CODE_TOKENS
        ),

        max_memory_messages=(
            settings.AGENT_MAX_CONTEXT_MESSAGES
        ),
    )

    return AgentContextBuilder(
        config=config,
    )
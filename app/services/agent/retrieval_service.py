import logging

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.code_index_state import CodeIndexState
from app.models.repository_index_job import RepositoryIndexJob

from app.schemas.rag import ContextBuildResponse

from app.services.agent.conversation_service import (
    ConversationService
)

from app.services.agent.memory_service import (
    MemoryContext,
    ShortTermMemoryService,
    get_memory_service
)

from app.services.agent.retrieval_query_builder import (
    RetrievalQueryBuilder
)

from app.services.rag.hybrid_search import (
    HybridSearchService
)

from app.services.rag.context_builder import (
    ContextBuilder,
)

from app.services.rag.retrieval_pipeline import (
    RetrievalPipeline,
)

from app.services.rag.factories import (
    get_reranker,
)

logger = logging.getLogger(__name__)


class AgentRetrievalError(Exception):
    """Base agent retrieval exception."""


class InvalidAgentRetrievalError(AgentRetrievalError):
    """Invalid retrieval configuration or request."""


class RepositoryNotIndexedError(AgentRetrievalError):
    """Repository has no usable indexed revision."""


class RepositoryIndexBusyError(AgentRetrievalError):
    """Repository indexing is currently in progress."""


class RepositoryRevisionChangedError(AgentRetrievalError):
    """Repository revision changed during retrieval."""


class AgentRetrievalExecutionError(AgentRetrievalError):
    """Repository retrieval execution failed."""

# ==========================================
# Configuration
# ==========================================
@dataclass(frozen=True, slots=True)
class AgentRetrievalConfig:

    top_k: int = 8
    max_context_chars: int = 30000
    strict_revision: bool = False

    def __post_init__(self):

        if (
            type(self.top_k) is not int
            or not 1 <= self.top_k <= 30
        ):
            raise InvalidAgentRetrievalError(
                "top_k must be between 1 and 30."
            )

        if (
            type(self.max_context_chars) is not int
            or not 1 <= self.max_context_chars <= 200000
        ):
            raise InvalidAgentRetrievalError(
                "max_context_chars must be between "
                "1 and 200000."
            )

        if type(self.strict_revision) is not bool:
            raise InvalidAgentRetrievalError(
                "strict_revision must be a boolean."
            )

# ==========================================
# Retrieval result
# ==========================================

@dataclass(frozen=True, slots=True)
class AgentRetrievalResult:

    conversation_id: UUID
    repository_id: int

    question: str
    retrieval_query: str

    indexed_commit_sha: str

    memory: MemoryContext

    context: ContextBuildResponse

    revision_filter_applied: bool

    @property
    def has_context(self) -> bool:

        return bool(
            self.context.context.strip()
            and self.context.sources
        )

    @property
    def chunks_included(self) -> int:

        return self.context.chunks_included


# ==========================================
# Agent Retrieval Service
# ==========================================

class AgentRetrievalService:

    ACTIVE_INDEX_JOB_STATUSES = (
        "queued",
        "running",
    )

    SUCCESSFUL_INDEX_JOB_STATUS = "completed"

    def __init__(
        self,
        config: AgentRetrievalConfig | None = None,
        memory_service: ShortTermMemoryService | None = None,
    ):
        self.config = (
            config
            if config is not None
            else AgentRetrievalConfig()
        )

        self.memory_service = (
            memory_service
            if memory_service is not None
            else get_memory_service()
        )


    # ==========================================
    # Repository indexing validation
    # ==========================================

    @classmethod
    def _get_indexed_revision(
        cls,
        db: Session,
        *,
        repository_id: int,
    ) -> str:

        # 1. Prevent retrieval during active indexing.
        active_job = db.scalar(
            select(RepositoryIndexJob.id)
            .where(
                RepositoryIndexJob.repository_id == repository_id,
                RepositoryIndexJob.status.in_(
                    cls.ACTIVE_INDEX_JOB_STATUSES
                ),
            )
            .limit(1)
        )

        if active_job is not None:
            raise RepositoryIndexBusyError(
                "Repository indexing is in progress."
            )

        # 2. Load current index state.
        state = db.scalar(
            select(CodeIndexState)
            .where(
                CodeIndexState.repository_id == repository_id
            )
            .execution_options(populate_existing=True)
        )

        # 3. Validate successful indexing.
        if (
            state is None
            or state.status != "completed"
            or not state.indexed_commit_sha
            or not state.indexed_commit_sha.strip()
        ):
            raise RepositoryNotIndexedError(
                "Repository must be successfully indexed first."
            )

        # 4. Return confirmed indexed revision.
        return state.indexed_commit_sha.strip()

    # ==========================================
    # Retrieve repository context
    # ==========================================

    async def retrieve(
            self,
            db : Session,
            *,
            user_id : int,
            conversation_id : UUID,
            question : str,
            exclude_message_id : UUID | None = None,
    ) -> AgentRetrievalResult:

        normalized_question = (
            RetrievalQueryBuilder.build(question = question)
        )

        conversation = (
            ConversationService.get_active_conversation(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
            )
        )

        repository_id = conversation.repository_id


        indexed_commit_sha = (
            self._get_indexed_revision(
                db,
                repository_id=repository_id
            )
        )

        memory = self.memory_service.build_memory(
            db,
            user_id=user_id,
            conversation_id=conversation_id,
            exclude_message_id=exclude_message_id
        )

        retrieval_query = RetrievalQueryBuilder.build(
            question=normalized_question,
            memory=memory,
        )

        # 6. Initialize existing RAG services.

        hybrid_search = None

        try:

            hybrid_search = HybridSearchService(
                db=db,
            )

            reranker = get_reranker()

            context_builder = ContextBuilder(
                max_chunks=self.config.top_k,
                max_context_chars=(
                    self.config.max_context_chars
                ),
            )

            pipeline = RetrievalPipeline(
                db=db,
                hybrid_search=hybrid_search,
                reranker=reranker,
                context_builder=context_builder,
            )

            # 7. Retrieve relevant repository code.

            context = await pipeline.retrieve(
                repository_id=repository_id,
                query=retrieval_query,
                top_k=self.config.top_k,
                commit_sha=(
                    indexed_commit_sha
                    if self.config.strict_revision
                    else None
                ),
            )

        except Exception as exc:

            logger.warning(
                "Agent retrieval failed for repository %s "
                "(%s)",
                repository_id,
                type(exc).__name__,
            )

            raise AgentRetrievalExecutionError(
                "Unable to retrieve repository context."
            ) from exc

        finally:

            if hybrid_search is not None:

                try:

                    await hybrid_search.close()

                except Exception:

                    logger.warning(
                        "Failed to close hybrid search "
                        "for repository %s",
                        repository_id,
                    )

        # 8. Detect indexing changes during retrieval.

        current_commit_sha = (
            self._get_indexed_revision(
                db,
                repository_id=repository_id,
            )
        )

        if current_commit_sha != indexed_commit_sha:

            raise RepositoryRevisionChangedError(
                "Repository revision changed during "
                "retrieval. Please retry."
            )

        # 9. Return structured retrieval result.

        return AgentRetrievalResult(
            conversation_id=conversation_id,
            repository_id=repository_id,
            question=normalized_question,
            retrieval_query=retrieval_query,
            indexed_commit_sha=indexed_commit_sha,
            memory=memory,
            context=context,
            revision_filter_applied=(
                self.config.strict_revision
            ),
        )


# ==========================================
# Service factory
# ==========================================

def get_agent_retrieval_service() -> AgentRetrievalService:

    return AgentRetrievalService()
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from app.schemas.rag import ContextSource

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.message_service import (
    MessageService,
)

from app.services.agent.retrieval_query_builder import (
    RetrievalQueryBuilder,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalService,
    get_agent_retrieval_service,
)

from app.services.agent.context_builder import (
    AgentContextBuilder,
    get_agent_context_builder,
)

from app.services.agent.prompt_builder import (
    QAPromptBuilder,
    get_qa_prompt_builder,
)
from app.services.agent.context_assessment_service import (
    ContextAssessment,
    ContextAssessmentService,
    ContextAvailability,
)

from app.services.agent.source_reference_validator import (
    CitationValidationStatus,
    SourceReferenceValidator,
    SourceReferenceValidationResult,
    SourceReferenceValidationError,
    get_source_reference_validator,
)

from app.services.ai.llm_gateway import (
    LLMGateway,
    get_llm_gateway,
)

from app.services.ai.providers.base import (
    LLMResponse,
)


# ==========================================
# Exceptions
# ==========================================

class AgentQAError(Exception):
    """Base codebase Q&A exception."""


class InvalidAgentQARequestError(AgentQAError):
    """Invalid Q&A request."""


class InvalidAgentQAResponseError(AgentQAError):
    """Invalid response returned by the LLM."""


# ==========================================
# Q&A result
# ==========================================

@dataclass(frozen=True, slots=True)
class AgentQAResult:

    conversation_id: UUID

    repository_id: int

    user_message_id: UUID

    assistant_message_id: UUID

    question: str

    answer: str

    provider: str

    model: str

    indexed_commit_sha: str

    available_sources: tuple[ContextSource, ...]

    input_tokens: int | None

    output_tokens: int | None

    estimated_input_tokens: int

    finish_reason: str | None

    has_repository_context: bool

    context_truncated: bool

    revision_filter_applied: bool

    cited_sources: tuple[ContextSource, ...]

    citation_validation_status: CitationValidationStatus

    context_assessment: ContextAssessment

    @property
    def source_count(self) -> int:

        return len(self.available_sources)

    @property
    def total_tokens(self) -> int | None:

        if (
            self.input_tokens is None
            or self.output_tokens is None
        ):

            return None

        return (
            self.input_tokens
            + self.output_tokens
        )

    @property
    def cited_source_count(self) -> int:

        return len(self.cited_sources)

    @property
    def cited_source_ids(self) -> tuple[str, ...]:

        return tuple(
            source.source_id
            for source in self.cited_sources
        )

    @property
    def available_source_count(self) -> int:

        return len(self.available_sources)

    @property
    def context_status(self) -> ContextAvailability:

        return self.context_assessment.status


# ==========================================
# Codebase Q&A Service
# ==========================================

class AgentQAService:
    """
    Orchestrate repository-aware conversations.

    Responsibilities:
    - Validate conversation ownership.
    - Persist user questions.
    - Retrieve repository context.
    - Build grounded prompts.
    - Execute the configured AI model.
    - Persist assistant responses.

    The caller owns the outer database transaction.
    """

    DEFAULT_TEMPERATURE = 0.2

    def __init__(
        self,
        retrieval_service: AgentRetrievalService | None = None,
        context_builder: AgentContextBuilder | None = None,
        prompt_builder: QAPromptBuilder | None = None,
        llm_gateway: LLMGateway | None = None,
        source_reference_validator: SourceReferenceValidator | None = None,
    ):

        self.retrieval_service = (
            retrieval_service
            if retrieval_service is not None
            else get_agent_retrieval_service()
        )

        self.context_builder = (
            context_builder
            if context_builder is not None
            else get_agent_context_builder()
        )

        self.prompt_builder = (
            prompt_builder
            if prompt_builder is not None
            else get_qa_prompt_builder()
        )

        self.llm_gateway = (
            llm_gateway
            if llm_gateway is not None
            else get_llm_gateway()
        )

        self.source_reference_validator = (
            source_reference_validator
            if source_reference_validator is not None
            else get_source_reference_validator()
        )

    # ==========================================
    # Request validation
    # ==========================================

    @staticmethod
    def _validate_request(
        *,
        user_id: int,
        conversation_id: UUID,
        question: str,
    ) -> str:

        if type(user_id) is not int or user_id <= 0:

            raise InvalidAgentQARequestError(
                "Invalid user ID."
            )

        if not isinstance(conversation_id, UUID):

            raise InvalidAgentQARequestError(
                "Invalid conversation ID."
            )

        try:

            return RetrievalQueryBuilder.build(
                question=question,
            )

        except ValueError as exc:

            raise InvalidAgentQARequestError(
                str(exc)
            ) from exc

    # ==========================================
    # Basic response validation
    # ==========================================

    @staticmethod
    def _validate_response(
        response: LLMResponse,
    ) -> str:

        if not isinstance(response, LLMResponse):

            raise InvalidAgentQAResponseError(
                "Invalid LLM response."
            )

        if (
            not isinstance(response.content, str)
            or not response.content.strip()
            or "\x00" in response.content
        ):

            raise InvalidAgentQAResponseError(
                "LLM returned an invalid answer."
            )

        if (
            len(response.content)
            > MessageService.MAX_CONTENT_LENGTH
        ):

            raise InvalidAgentQAResponseError(
                "LLM answer exceeds message size limit."
            )

        for value in (
            response.provider,
            response.model,
        ):

            if (
                not isinstance(value, str)
                or not value.strip()
                or "\x00" in value
            ):

                raise InvalidAgentQAResponseError(
                    "Invalid LLM provider or model."
                )

        for token_count in (
            response.input_tokens,
            response.output_tokens,
        ):

            if token_count is None:

                continue

            if (
                type(token_count) is not int
                or token_count < 0
            ):

                raise InvalidAgentQAResponseError(
                    "Invalid LLM token usage."
                )

        return response.content.strip()

    # ==========================================
    # Source reference validation
    # ==========================================

    def _validate_source_references(
        self,
        *,
        answer: str,
        available_sources: tuple[ContextSource, ...],
    ) -> SourceReferenceValidationResult:

        try:

            return self.source_reference_validator.validate(
                answer=answer,
                available_sources=available_sources,
            )

        except SourceReferenceValidationError as exc:

            raise InvalidAgentQAResponseError(
                "LLM answer failed source "
                "reference validation."
            ) from exc

    # ==========================================
    # Response metadata
    # ==========================================

    @staticmethod
    def _build_response_metadata(
        *,
        response: LLMResponse,
        context,
        prompt,
        citation_result: SourceReferenceValidationResult,
    ) -> dict:

        return {
            "type": "codebase_qa",

            "provider": response.provider,

            "model": response.model,

            "repository_id": context.repository_id,

            "indexed_commit_sha": (
                context.indexed_commit_sha
            ),

            "revision_filter_applied": (
                context.revision_filter_applied
            ),

            "usage": {
                "input_tokens": response.input_tokens,

                "output_tokens": response.output_tokens,

                "estimated_input_tokens": (
                    prompt.estimated_input_tokens
                ),
            },

            "finish_reason": response.finish_reason,

            "has_repository_context": (
                context.has_repository_context
            ),

            "context_truncated": (
                context.context_truncated
            ),

            "context_assessment": (
                prompt.context_assessment.to_metadata()
            ),

            "citation_validation_status": (
                citation_result.status
            ),

            "available_source_count": (
                citation_result.available_source_count
            ),

            "cited_source_count": (
                citation_result.cited_source_count
            ),

            "cited_source_ids": list(
                citation_result.cited_source_ids
            ),

            "available_sources": [
                source.model_dump(mode="json")
                for source in context.sources
            ],

            "cited_sources": [
                source.model_dump(mode="json")
                for source in citation_result.cited_sources
            ],
        }

        # ==========================================
    # Execute codebase Q&A
    # ==========================================

    async def ask(
        self,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        question: str,
    ) -> AgentQAResult:

        # 1. Validate request.

        question = self._validate_request(
            user_id=user_id,
            conversation_id=conversation_id,
            question=question,
        )

        # The caller owns the outer transaction.

        with db.begin_nested():

            # 2. Validate conversation ownership.

            conversation = (
                ConversationService.get_active_conversation(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    for_update=True,
                )
            )

            repository_id = conversation.repository_id

            # 3. Persist current user question.

            user_message = (
                MessageService.add_user_message(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    content=question,
                )
            )

            # 4. Retrieve repository context and memory.

            retrieval = await self.retrieval_service.retrieve(
                db,
                user_id=user_id,
                conversation_id=conversation_id,
                question=question,
                exclude_message_id=user_message.id,
            )

            # 5. Validate retrieval scope.

            if (
                retrieval.conversation_id != conversation_id
                or retrieval.repository_id != repository_id
                or retrieval.question != question
            ):

                raise InvalidAgentQAResponseError(
                    "Retrieval scope mismatch."
                )

            # 6. Build bounded context.

            context = self.context_builder.build(
                retrieval
            )

            # 7. Build context-aware prompt.

            prompt = self.prompt_builder.build(
                context
            )

            # 8. Validate prompt source manifest.

            if prompt.source_ids != tuple(
                source.source_id
                for source in context.sources
            ):

                raise InvalidAgentQAResponseError(
                    "Prompt source manifest mismatch."
                )

            # 9. Validate context assessment consistency.

            expected_assessment = (
                ContextAssessmentService.assess(
                    context
                )
            )

            if (
                prompt.context_assessment
                != expected_assessment
            ):

                raise InvalidAgentQAResponseError(
                    "Prompt context assessment mismatch."
                )

            # 10. Execute configured AI model.

            response = await self.llm_gateway.generate(
                db,
                user_id=user_id,
                messages=prompt.messages,
                temperature=self.DEFAULT_TEMPERATURE,
                max_tokens=prompt.max_output_tokens,
            )

            # 11. Validate basic LLM response.

            answer = self._validate_response(
                response
            )

            # 12. Validate source references.

            citation_result = (
                self._validate_source_references(
                    answer=answer,
                    available_sources=context.sources,
                )
            )

            # 13. Build response metadata.

            metadata = self._build_response_metadata(
                response=response,
                context=context,
                prompt=prompt,
                citation_result=citation_result,
            )

            # 14. Persist validated assistant answer.

            assistant_message = (
                MessageService.add_assistant_message(
                    db,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    content=answer,
                    metadata=metadata,
                )
            )

            # 15. Build final result.

            result = AgentQAResult(
                conversation_id=conversation_id,

                repository_id=repository_id,

                user_message_id=user_message.id,

                assistant_message_id=assistant_message.id,

                question=question,

                answer=answer,

                provider=response.provider,

                model=response.model,

                indexed_commit_sha=(
                    context.indexed_commit_sha
                ),

                available_sources=context.sources,

                input_tokens=response.input_tokens,

                output_tokens=response.output_tokens,

                estimated_input_tokens=(
                    prompt.estimated_input_tokens
                ),

                finish_reason=response.finish_reason,

                has_repository_context=(
                    context.has_repository_context
                ),

                context_truncated=(
                    context.context_truncated
                ),

                revision_filter_applied=(
                    context.revision_filter_applied
                ),

                cited_sources=(
                    citation_result.cited_sources
                ),

                citation_validation_status=(
                    citation_result.status
                ),

                context_assessment=(
                    prompt.context_assessment
                ),
            )

        return result


# ==========================================
# Service factory
# ==========================================

def get_agent_qa_service() -> AgentQAService:

    return AgentQAService()
from app.schemas.agent_chat import (
    AgentAskResponse,
    AgentTokenUsageResponse,
    ContextAssessmentResponse,
)

from app.services.agent.qa_service import (
    AgentQAResult,
)


class AgentChatResponseMapper:
    """
    Convert internal agent results into public
    API response schemas.

    This mapper does not access the database
    or execute external API requests.
    """

    @staticmethod
    def map_ask_response(
        result: AgentQAResult,
    ) -> AgentAskResponse:

        return AgentAskResponse(
            conversation_id=result.conversation_id,

            repository_id=result.repository_id,

            user_message_id=result.user_message_id,

            assistant_message_id=(
                result.assistant_message_id
            ),

            question=result.question,

            answer=result.answer,

            provider=result.provider,

            model=result.model,

            indexed_commit_sha=(
                result.indexed_commit_sha
            ),

            finish_reason=result.finish_reason,

            has_repository_context=(
                result.has_repository_context
            ),

            context_truncated=(
                result.context_truncated
            ),

            revision_filter_applied=(
                result.revision_filter_applied
            ),

            context_assessment=(
                ContextAssessmentResponse.model_validate(
                    result.context_assessment
                )
            ),

            citation_validation_status=(
                result.citation_validation_status
            ),

            available_source_count=(
                result.available_source_count
            ),

            cited_source_count=(
                result.cited_source_count
            ),

            cited_source_ids=list(
                result.cited_source_ids
            ),

            available_sources=[
                source.model_copy(deep=True)
                for source in result.available_sources
            ],

            cited_sources=[
                source.model_copy(deep=True)
                for source in result.cited_sources
            ],

            usage=AgentTokenUsageResponse(
                input_tokens=result.input_tokens,

                output_tokens=result.output_tokens,

                total_tokens=result.total_tokens,

                estimated_input_tokens=(
                    result.estimated_input_tokens
                ),
            ),
        )
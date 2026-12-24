from dataclasses import dataclass, asdict
from typing import Literal

from app.services.agent.context_builder import (
    AgentContext,
)

ContextAvailability = Literal[
    "available",
    "partial",
    "unavailable",
]

# ==========================================
# Exceptions
# ==========================================

class ContextAssessmentError(ValueError):
    """Base context assessment error."""

class InvalidContextAssessmentError(
    ContextAssessmentError
):
    """Invalid context supplied for assessment."""

# ==========================================
# Context assessment result
# ==========================================

@dataclass(frozen=True, slots=True)
class ContextAssessment:

    status: ContextAvailability

    source_count: int

    repository_context_truncated: bool

    conversation_memory_truncated: bool

    revision_filter_applied: bool

    @property
    def has_repository_context(self) -> bool:

        return self.status != "unavailable"

    def to_metadata(self) -> dict:

        return asdict(self)

# ==========================================
# Context assessment service
# ==========================================

class ContextAssessmentService:
    """
    Assess repository evidence availability.

    Available context does not guarantee
    sufficient evidence to answer a question.

    This service does not access the database,
    execute tools or call an LLM.
    """

    @staticmethod
    def assess(
        context: AgentContext,
    ) -> ContextAssessment:

        if not isinstance(context, AgentContext):

            raise InvalidContextAssessmentError(
                "Invalid agent context."
            )

        if bool(context.repository_context.strip()) != bool(
            context.sources
        ):

            raise InvalidContextAssessmentError(
                "Repository context and sources "
                "are inconsistent."
            )

        status: ContextAvailability

        if not context.has_repository_context:

            status = "unavailable"

        elif context.repository_context_truncated:

            status = "partial"

        else:

            status = "available"

        return ContextAssessment(
            status=status,

            source_count=len(context.sources),

            repository_context_truncated=(
                context.repository_context_truncated
            ),

            conversation_memory_truncated=(
                context.memory_truncated
            ),

            revision_filter_applied=(
                context.revision_filter_applied
            ),
        )

# ==========================================
# Service factory
# ==========================================

def get_context_assessment_service(
) -> ContextAssessmentService:

    return ContextAssessmentService()
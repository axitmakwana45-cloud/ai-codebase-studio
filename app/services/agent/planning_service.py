import json

from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.settings import get_settings

from app.schemas.agent_plan import (
    AgentPlanRequest,
    AgentPlanResponse,
    ExecutionPlan,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.retrieval_query_builder import (
    RetrievalQueryBuilder,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalConfig,
    AgentRetrievalService,
)

from app.services.agent.context_builder import (
    AgentContextBuilder,
    get_agent_context_builder,
)

from app.services.agent.planning_prompt_builder import (
    PlanningPromptBuilder,
    get_planning_prompt_builder,
)

from app.services.ai.llm_gateway import (
    LLMGateway,
    get_llm_gateway,
)

from app.services.ai.providers.base import (
    LLMResponse,
)
from app.services.agent.tool_registry import (
    ToolRegistry,
    get_tool_registry,
)

from app.services.agent.plan_validator import (
    PlanValidator,
    PlanValidationError,
)

# ==========================================
# Exceptions
# ==========================================

class AgentPlanningError(Exception):
    """Base agent planning exception."""


class InvalidAgentPlanningRequestError(
    AgentPlanningError
):
    """Invalid planning request."""


class InvalidAgentPlanResponseError(
    AgentPlanningError
):
    """Invalid LLM-generated execution plan."""


# ==========================================
# Agent planning service
# ==========================================

class AgentPlanningService:
    """
    Generate validated repository-aware execution plans.

    Responsibilities:
    - Validate the user task.
    - Validate conversation ownership.
    - Retrieve repository context.
    - Build a bounded planning prompt.
    - Call the user's configured LLM.
    - Validate structured execution plans.

    This service does not persist plans or execute tools.
    The caller owns the database transaction.
    """

    DEFAULT_TEMPERATURE = 0.2

    MAX_RESPONSE_LENGTH = 100_000

    def __init__(
        self,
        retrieval_service: AgentRetrievalService | None = None,
        context_builder: AgentContextBuilder | None = None,
        prompt_builder: PlanningPromptBuilder | None = None,
        llm_gateway: LLMGateway | None = None,
        max_steps: int | None = None,
        tool_registry: ToolRegistry | None = None,
    ):

        self.max_steps = (
            max_steps
            if max_steps is not None
            else get_settings().AGENT_MAX_STEPS
        )

        if (
            type(self.max_steps) is not int
            or self.max_steps <= 0
        ):
            raise InvalidAgentPlanningRequestError(
                "Invalid maximum plan steps."
            )

        self.tool_registry = (
            tool_registry
            if tool_registry is not None
            else get_tool_registry()
        )

        self.retrieval_service = (
            retrieval_service
            if retrieval_service is not None
            else AgentRetrievalService(
                config=AgentRetrievalConfig(
                    strict_revision=True,
                ),
            )
        )

        self.context_builder = (
            context_builder
            if context_builder is not None
            else get_agent_context_builder()
        )

        self.prompt_builder = (
            prompt_builder
            if prompt_builder is not None
            else PlanningPromptBuilder(
                tool_registry=self.tool_registry,
            )
        )

        self.plan_validator = PlanValidator(
            tool_registry=self.tool_registry,
        )

        self.llm_gateway = (
            llm_gateway
            if llm_gateway is not None
            else get_llm_gateway()
        )

    # ==========================================
    # Request validation
    # ==========================================

    @staticmethod
    def _validate_request(
        *,
        user_id: int,
        conversation_id: UUID,
        task: str,
    ) -> AgentPlanRequest:

        if type(user_id) is not int or user_id <= 0:

            raise InvalidAgentPlanningRequestError(
                "Invalid user ID."
            )

        if not isinstance(conversation_id, UUID):

            raise InvalidAgentPlanningRequestError(
                "Invalid conversation ID."
            )

        try:

            task = RetrievalQueryBuilder.build(
                question=task,
            )

            return AgentPlanRequest(
                conversation_id=conversation_id,
                task=task,
            )

        except (ValueError, ValidationError) as exc:

            raise InvalidAgentPlanningRequestError(
                "Invalid coding task."
            ) from exc

    # ==========================================
    # LLM response validation
    # ==========================================

    @classmethod
    def _validate_response(
        cls,
        response: LLMResponse,
    ) -> str:

        if not isinstance(response, LLMResponse):

            raise InvalidAgentPlanResponseError(
                "Invalid LLM response."
            )

        if (
            not isinstance(response.content, str)
            or not response.content.strip()
            or "\x00" in response.content
        ):

            raise InvalidAgentPlanResponseError(
                "LLM returned an invalid plan."
            )

        if len(response.content) > cls.MAX_RESPONSE_LENGTH:

            raise InvalidAgentPlanResponseError(
                "LLM response exceeds size limit."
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

                raise InvalidAgentPlanResponseError(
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

                raise InvalidAgentPlanResponseError(
                    "Invalid LLM token usage."
                )

        if response.finish_reason is not None:

            if not isinstance(
                response.finish_reason,
                str,
            ):

                raise InvalidAgentPlanResponseError(
                    "Invalid LLM finish reason."
                )

            finish_reason = (
                response.finish_reason.strip().lower()
            )

            if finish_reason in {
                "length",
                "max_tokens",
                "max_output_tokens",
                "content_filter",
                "safety",
                "recitation",
            }:

                raise InvalidAgentPlanResponseError(
                    "LLM did not complete plan generation."
                )

        return response.content.strip()

    # ==========================================
    # JSON response parsing
    # ==========================================

    @staticmethod
    def _reject_duplicate_keys(
        pairs: list[tuple],
    ) -> dict:

        result = {}

        for key, value in pairs:

            if key in result:

                raise ValueError(
                    "Duplicate JSON key."
                )

            result[key] = value

        return result

    @staticmethod
    def _reject_invalid_constant(value: str):

        raise ValueError(
            "Invalid JSON numeric constant."
        )

    @classmethod
    def _parse_plan(
        cls,
        content: str,
    ) -> ExecutionPlan:

        content = content.strip()

        # Some providers wrap JSON in Markdown fences.
        # Accept one complete fenced JSON response.

        lines = content.splitlines()

        if (
            len(lines) >= 3
            and lines[0].strip().lower()
            in {"```json", "```"}
            and lines[-1].strip() == "```"
        ):

            content = "\n".join(
                lines[1:-1]
            ).strip()

        try:

            payload = json.loads(
                content,
                object_pairs_hook=(
                    cls._reject_duplicate_keys
                ),
                parse_constant=(
                    cls._reject_invalid_constant
                ),
            )

            return ExecutionPlan.model_validate(
                payload
            )

        except (
            ValueError,
            ValidationError,
            RecursionError,
        ) as exc:

            raise InvalidAgentPlanResponseError(
                "LLM returned an invalid "
                "structured execution plan."
            ) from exc

    # ==========================================
    # Plan validation
    # ==========================================

    def _validate_plan(
        self,
        plan: ExecutionPlan,
        *,
        available_source_ids: tuple[str, ...],
    ) -> ExecutionPlan:

        try:

            return self.plan_validator.validate(
                plan,
                max_steps=self.max_steps,
                available_source_ids=(
                    available_source_ids
                ),
            )

        except PlanValidationError as exc:

            raise InvalidAgentPlanResponseError(
                str(exc)
            ) from exc

    # ==========================================
    # Generate execution plan
    # ==========================================

    async def generate_plan(
        self,
        db: Session,
        *,
        user_id: int,
        conversation_id: UUID,
        task: str,
    ) -> AgentPlanResponse:

        # 1. Validate request.

        request = self._validate_request(
            user_id=user_id,
            conversation_id=conversation_id,
            task=task,
        )

        # 2. Validate conversation ownership.

        conversation = (
            ConversationService.get_active_conversation(
                db,
                user_id=user_id,
                conversation_id=request.conversation_id,
            )
        )

        repository_id = conversation.repository_id

        # 3. Retrieve repository context and memory.

        retrieval = await self.retrieval_service.retrieve(
            db,
            user_id=user_id,
            conversation_id=request.conversation_id,
            question=request.task,
        )

        # 4. Validate retrieval scope.

        if (
            retrieval.conversation_id
            != request.conversation_id

            or retrieval.repository_id
            != repository_id

            or retrieval.question
            != request.task
        ):

            raise InvalidAgentPlanResponseError(
                "Planning retrieval scope mismatch."
            )

        if not retrieval.revision_filter_applied:

            raise InvalidAgentPlanResponseError(
                "Planning requires strict "
                "repository revision filtering."
            )

        # 5. Build bounded agent context.

        context = self.context_builder.build(
            retrieval
        )

        # 6. Build planning prompt.

        prompt = self.prompt_builder.build(
            context,
            max_steps=self.max_steps,
        )

        # 7. Validate prompt source manifest.

        expected_source_ids = tuple(
            source.source_id
            for source in context.sources
        )

        if prompt.source_ids != expected_source_ids:

            raise InvalidAgentPlanResponseError(
                "Planning source manifest mismatch."
            )

        # 8. Call the user's configured AI model.

        response = await self.llm_gateway.generate(
            db,
            user_id=user_id,
            messages=prompt.messages,
            temperature=self.DEFAULT_TEMPERATURE,
            max_tokens=prompt.max_output_tokens,
        )

        # 9. Validate raw LLM response.

        content = self._validate_response(
            response
        )

        # 10. Parse structured JSON.

        plan = self._parse_plan(
            content
        )

        # 11. Validate plan steps and sources.

        plan = self._validate_plan(
            plan,
            available_source_ids=(
                expected_source_ids
            ),
        )

        # 12. Return validated plan.

        return AgentPlanResponse(
            conversation_id=request.conversation_id,

            repository_id=repository_id,

            task=request.task,

            plan=plan,

            provider=response.provider,

            model=response.model,

            indexed_commit_sha=(
                context.indexed_commit_sha
            ),

            revision_filter_applied=(
                context.revision_filter_applied
            ),

            available_sources=list(
                context.sources
            ),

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
        )


# ==========================================
# Service factory
# ==========================================

def get_agent_planning_service() -> AgentPlanningService:

    return AgentPlanningService()
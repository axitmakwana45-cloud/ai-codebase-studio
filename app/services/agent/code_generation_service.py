import json

from uuid import UUID

from pydantic import ValidationError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.repository import Repository

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
    CodeGenerationResult,
    GeneratedCode,
    PreparedFileChange,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.plan_persistence_service import (
    PlanPersistenceService,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalConfig,
    AgentRetrievalService,
)

from app.services.agent.file_context_service import (
    FileContextService,
)

from app.services.agent.code_generation_prompt_builder import (
    CodeGenerationPromptBuilder,
)

from app.services.agent.tool_registry import (
    ToolRegistry,
)

from app.services.ai.llm_gateway import (
    LLMGateway,
    get_llm_gateway,
)

from app.services.ai.providers.base import LLMResponse

from app.services.github.client import GitHubClient


# ==========================================
# Exceptions
# ==========================================

class CodeGenerationError(Exception):
    """Base code generation exception."""


class InvalidCodeGenerationRequestError(
    CodeGenerationError
):
    """Invalid code generation request."""


class InvalidGeneratedCodeError(CodeGenerationError):
    """Invalid LLM-generated code."""


class CodeGenerationRevisionError(CodeGenerationError):
    """Repository revision mismatch."""


# ==========================================
# Code generation service
# ==========================================

class CodeGenerationService:

    DEFAULT_TEMPERATURE = 0.2

    MAX_RESPONSE_LENGTH = 200_000

    def __init__(
        self,
        plan_service: PlanPersistenceService | None = None,
        file_context_service: FileContextService | None = None,
        retrieval_service: AgentRetrievalService | None = None,
        prompt_builder: CodeGenerationPromptBuilder | None = None,
        llm_gateway: LLMGateway | None = None,
        tool_registry: ToolRegistry | None = None,
    ):

        self.plan_service = (
            plan_service or PlanPersistenceService()
        )

        self.file_context_service = (
            file_context_service or FileContextService()
        )

        self.retrieval_service = (
            retrieval_service
            or AgentRetrievalService(
                config=AgentRetrievalConfig(
                    strict_revision=True,
                    top_k=5,
                    max_context_chars=12000,
                )
            )
        )

        self.prompt_builder = (
            prompt_builder
            or CodeGenerationPromptBuilder()
        )

        self.llm_gateway = (
            llm_gateway or get_llm_gateway()
        )

        self.tool_registry = (
            tool_registry or ToolRegistry()
        )

    # ==========================================
    # Repository ownership
    # ==========================================

    @staticmethod
    def _get_repository(
        db: Session,
        *,
        user_id: int,
        repository_id: int,
    ) -> Repository:

        repository = db.scalar(
            select(Repository).where(
                Repository.id == repository_id,
                Repository.user_id == user_id,
            )
        )

        if repository is None:
            raise InvalidCodeGenerationRequestError(
                "Repository not found."
            )

        return repository

    # ==========================================
    # Validate indexed revision
    # ==========================================

    @staticmethod
    def _ensure_revision(
        db: Session,
        *,
        repository_id: int,
        expected_commit_sha: str,
    ):

        current_commit_sha = (
            AgentRetrievalService._get_indexed_revision(
                db,
                repository_id=repository_id,
            )
        )

        if current_commit_sha != expected_commit_sha:
            raise CodeGenerationRevisionError(
                "Repository revision changed. "
                "Generate a new execution plan."
            )

    # ==========================================
    # Validate LLM response
    # ==========================================

    @classmethod
    def _parse_response(
        cls,
        response: LLMResponse,
    ) -> GeneratedCode:

        if not isinstance(response, LLMResponse):
            raise InvalidGeneratedCodeError(
                "Invalid LLM response."
            )

        if (
            not isinstance(response.content, str)
            or not response.content.strip()
            or len(response.content)
            > cls.MAX_RESPONSE_LENGTH
            or "\x00" in response.content
        ):
            raise InvalidGeneratedCodeError(
                "Invalid generated response content."
            )

        for value in (
            response.provider,
            response.model,
        ):

            if (
                not isinstance(value, str)
                or not value.strip()
            ):
                raise InvalidGeneratedCodeError(
                    "Missing LLM response metadata."
                )

        for count in (
            response.input_tokens,
            response.output_tokens,
        ):

            if count is not None and (
                type(count) is not int
                or count < 0
            ):
                raise InvalidGeneratedCodeError(
                    "Invalid token usage."
                )

        if (
            response.finish_reason is not None
            and not isinstance(
                response.finish_reason,
                str,
            )
        ):
            raise InvalidGeneratedCodeError(
                "Invalid finish reason."
            )

        finish_reason = (
            response.finish_reason or ""
        ).lower()

        if finish_reason in {
            "length",
            "max_tokens",
            "max_output_tokens",
            "content_filter",
            "safety",
            "recitation",
        }:
            raise InvalidGeneratedCodeError(
                "LLM response was incomplete or blocked."
            )

        content = response.content.strip()

        # Accept one complete Markdown JSON fence.
        lines = content.splitlines()

        if (
            len(lines) >= 3
            and lines[0].lower() in {
                "```json",
                "```",
            }
            and lines[-1] == "```"
        ):
            content = "\n".join(
                lines[1:-1]
            )

        def reject_duplicate_keys(pairs):

            result = {}

            for key, value in pairs:

                if key in result:
                    raise ValueError(
                        "Duplicate JSON key."
                    )

                result[key] = value

            return result

        def reject_constant(value):

            raise ValueError(
                "Invalid JSON constant."
            )

        try:

            data = json.loads(
                content,
                object_pairs_hook=reject_duplicate_keys,
                parse_constant=reject_constant,
            )

            return GeneratedCode.model_validate(data)

        except (
            ValueError,
            ValidationError,
            RecursionError,
        ) as exc:

            raise InvalidGeneratedCodeError(
                "LLM did not return valid generated code."
            ) from exc

    # ==========================================
    # Match generated changes with source files
    # ==========================================

    @staticmethod
    def _prepare_changes(
        generated: GeneratedCode,
        snapshots: tuple,
    ) -> list[PreparedFileChange]:

        source_map = {
            snapshot.file_path: snapshot
            for snapshot in snapshots
        }

        changes = []

        for change in generated.changes:

            snapshot = source_map.get(
                change.file_path
            )

            if snapshot is None:
                raise InvalidGeneratedCodeError(
                    "Generated unauthorized file change."
                )

            expected_operation = (
                "modify"
                if snapshot.exists
                else "create"
            )

            if change.operation != expected_operation:
                raise InvalidGeneratedCodeError(
                    "Invalid generated file operation."
                )

            if (
                snapshot.exists
                and snapshot.content == change.content
            ):
                raise InvalidGeneratedCodeError(
                    "Generated file contains no changes."
                )

            changes.append(
                PreparedFileChange(
                    file_path=change.file_path,
                    operation=change.operation,
                    description=change.description,
                    original_content=snapshot.content,
                    proposed_content=change.content,
                    original_content_hash=(
                        snapshot.content_hash
                    ),
                    original_blob_sha=(
                        snapshot.blob_sha
                    ),
                )
            )

        return changes

    # ==========================================
    # Main code generation workflow
    # ==========================================

    async def generate(
        self,
        db: Session,
        *,
        user_id: int,
        request: CodeGenerationRequest,
        github_client: GitHubClient,
    ) -> CodeGenerationResult:

        if (
            type(user_id) is not int
            or user_id <= 0
        ):
            raise InvalidCodeGenerationRequestError(
                "Invalid user ID."
            )

        if not isinstance(
            request,
            CodeGenerationRequest,
        ):
            raise InvalidCodeGenerationRequestError(
                "Invalid code generation request."
            )

        # 1. Retrieve user-owned execution plan.

        stored_plan = self.plan_service.get_plan(
            db,
            user_id=user_id,
            task_id=request.task_id,
        )

        if stored_plan.status not in {
            "queued",
            "running",
        }:
            raise InvalidCodeGenerationRequestError(
                "Task is not available for code generation."
            )

        if stored_plan.conversation_id is None:
            raise InvalidCodeGenerationRequestError(
                "Task conversation is unavailable."
            )

        ConversationService.get_active_conversation(
            db,
            user_id=user_id,
            conversation_id=stored_plan.conversation_id,
        )

        # 2. Identify the requested patch step.

        step = next(
            (
                item
                for item in stored_plan.steps
                if item.id == request.step_id
            ),
            None,
        )

        if (
            step is None
            or step.tool_name != "generate_patch"
            or step.status not in {
                "pending",
                "running",
            }
        ):
            raise InvalidCodeGenerationRequestError(
                "Valid generate_patch step is required."
            )

        # Check persisted step against original plan.

        original_step = next(
            (
                item
                for item in stored_plan.plan.plan.steps
                if item.step_number == step.step_number
            ),
            None,
        )

        if (
            original_step is None
            or original_step.tool_name != step.tool_name
            or original_step.tool_arguments
            != step.tool_arguments
            or original_step.description
            != step.description
            or original_step.title != step.title
            or original_step.source_ids != step.source_ids
        ):
            raise InvalidCodeGenerationRequestError(
                "Stored execution step mismatch."
            )

        arguments = (
            self.tool_registry.validate_arguments(
                "generate_patch",
                step.tool_arguments,
            )
        )

        planned_paths = set(
            arguments.get("target_files", [])
        )

        # Explicit user-selected targets are required.
        # An empty planned list does not authorize
        # arbitrary LLM-selected repository paths.

        if planned_paths and not set(
            request.target_files
        ).issubset(planned_paths):

            raise InvalidCodeGenerationRequestError(
                "Requested files are outside the "
                "execution plan."
            )

        # 3. Validate repository ownership and revision.

        repository = self._get_repository(
            db,
            user_id=user_id,
            repository_id=stored_plan.repository_id,
        )

        indexed_commit_sha = (
            stored_plan.plan.indexed_commit_sha
        )

        if not stored_plan.plan.revision_filter_applied:
            raise CodeGenerationRevisionError(
                "Strict revision filtering is required."
            )

        self._ensure_revision(
            db,
            repository_id=repository.id,
            expected_commit_sha=indexed_commit_sha,
        )

        # Verify GitHub repository identity using the
        # authenticated client's current permissions.

        github_repository = await github_client.get(
            self.file_context_service._repository_path(
                repository.owner,
                repository.name,
            )
        )

        if (
            not isinstance(github_repository, dict)
            or github_repository.get("id")
            != repository.github_repo_id
        ):
            raise InvalidCodeGenerationRequestError(
                "GitHub repository identity mismatch."
            )

        # 4. Retrieve relevant RAG context.

        retrieval = await self.retrieval_service.retrieve(
            db,
            user_id=user_id,
            conversation_id=stored_plan.conversation_id,
            question=arguments["instruction"],
        )

        if (
            retrieval.repository_id != repository.id
            or retrieval.conversation_id
            != stored_plan.conversation_id
            or retrieval.indexed_commit_sha
            != indexed_commit_sha
            or not retrieval.revision_filter_applied
        ):
            raise CodeGenerationRevisionError(
                "Retrieved repository context mismatch."
            )

        # 5. Retrieve complete target file snapshots.

        snapshots = await self.file_context_service.retrieve(
            github_client,
            owner=repository.owner,
            repo=repository.name,
            commit_sha=indexed_commit_sha,
            target_files=request.target_files,
        )

        if (
            tuple(
                snapshot.file_path
                for snapshot in snapshots
            )
            != tuple(request.target_files)
        ):
            raise InvalidCodeGenerationRequestError(
                "Target source snapshot mismatch."
            )

        # 6. Build code generation prompt.

        prompt = self.prompt_builder.build(
            stored_plan=stored_plan,
            step=step,
            snapshots=snapshots,
            repository_context=retrieval.context.context,
        )

        # 7. Generate code using the selected AI model.

        response = await self.llm_gateway.generate(
            db,
            user_id=user_id,
            messages=prompt.messages,
            temperature=self.DEFAULT_TEMPERATURE,
            max_tokens=prompt.max_output_tokens,
        )

        # 8. Parse and validate structured response.

        generated = self._parse_response(response)

        prepared_changes = self._prepare_changes(
            generated,
            snapshots,
        )

        # 9. Check revision and task again.

        self._ensure_revision(
            db,
            repository_id=repository.id,
            expected_commit_sha=indexed_commit_sha,
        )

        current_plan = self.plan_service.get_plan(
            db,
            user_id=user_id,
            task_id=request.task_id,
        )

        if (
            current_plan.status not in {
                "queued",
                "running",
            }
            or current_plan.plan != stored_plan.plan
            or current_plan.repository_id
            != stored_plan.repository_id
            or current_plan.conversation_id
            != stored_plan.conversation_id
        ):
            raise InvalidCodeGenerationRequestError(
                "Task changed during code generation."
            )

        current_step = next(
            (
                item
                for item in current_plan.steps
                if item.id == request.step_id
            ),
            None,
        )

        if current_step != step:
            raise InvalidCodeGenerationRequestError(
                "Execution step changed during generation."
            )

        ConversationService.get_active_conversation(
            db,
            user_id=user_id,
            conversation_id=stored_plan.conversation_id,
        )

        # 10. Return prepared code changes.
        # No database writes or GitHub modifications.

        return CodeGenerationResult(
            task_id=request.task_id,
            step_id=request.step_id,
            repository_id=repository.id,
            indexed_commit_sha=indexed_commit_sha,
            summary=generated.summary,
            changes=prepared_changes,
            provider=response.provider,
            model=response.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            finish_reason=response.finish_reason,
        )


def get_code_generation_service():

    return CodeGenerationService()
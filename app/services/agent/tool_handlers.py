from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import aliased

from app.models.agent_patch import AgentPatch
from app.models.agent_task import AgentTask
from app.models.code_dependency import CodeDependency
from app.models.code_file import CodeFile
from app.models.code_index_state import CodeIndexState
from app.models.code_symbol import CodeSymbol
from app.models.oauth_account import OAuthAccount
from app.models.repository import Repository
from app.schemas.agent_codegen import CodeGenerationRequest
from app.schemas.agent_execution import AgentExecutionRequest
from app.services.agent.execution_orchestrator import (
    ExecutionOrchestrator,
)
from app.services.agent.file_context_service import (
    FileContextService,
)
from app.services.agent.patch_generation_service import (
    PatchGenerationService,
)
from app.services.agent.retrieval_service import (
    AgentRetrievalConfig,
    AgentRetrievalService,
)
from app.services.agent.tool_executor import (
    ToolExecutionContext,
    ToolExecutor,
)
from app.services.github.client import GitHubClient


class AgentToolHandlers:
    def __init__(
        self,
        *,
        retrieval_service: AgentRetrievalService | None = None,
        file_context_service: FileContextService | None = None,
        patch_generation_service: PatchGenerationService | None = None,
        execution_orchestrator: ExecutionOrchestrator | None = None,
    ):
        self.retrieval_service = retrieval_service or AgentRetrievalService(
            config=AgentRetrievalConfig(strict_revision=True)
        )
        self.file_context_service = (
            file_context_service or FileContextService()
        )
        self.patch_generation_service = (
            patch_generation_service or PatchGenerationService()
        )
        self.execution_orchestrator = (
            execution_orchestrator or ExecutionOrchestrator()
        )

    def as_mapping(self) -> dict[str, Any]:
        return {
            "search_code": self.search_code,
            "read_file": self.read_file,
            "find_symbol": self.find_symbol,
            "get_dependencies": self.get_dependencies,
            "generate_patch": self.generate_patch,
            "run_tests": self.run_tests,
        }

    @staticmethod
    def _get_task_repository(
        context: ToolExecutionContext,
    ) -> tuple[AgentTask, Repository, str]:
        task = context.db.scalar(
            select(AgentTask).where(
                AgentTask.id == context.task_id,
                AgentTask.user_id == context.user_id,
                AgentTask.repository_id == context.repository_id,
            )
        )
        if task is None or not isinstance(task.plan_data, dict):
            raise ValueError("The owned task plan is unavailable.")

        revision = task.plan_data.get("indexed_commit_sha")
        if (
            not isinstance(revision, str)
            or len(revision) != 40
            or any(char not in "0123456789abcdef" for char in revision)
        ):
            raise ValueError("The task has no valid indexed revision.")

        repository = context.db.scalar(
            select(Repository).where(
                Repository.id == task.repository_id,
                Repository.user_id == context.user_id,
            )
        )
        if repository is None:
            raise ValueError("The owned repository is unavailable.")

        index_state = context.db.scalar(
            select(CodeIndexState).where(
                CodeIndexState.repository_id == repository.id,
            )
        )
        if (
            index_state is None
            or index_state.status != "completed"
            or index_state.indexed_commit_sha != revision
        ):
            raise ValueError(
                "The repository index no longer matches the task revision."
            )

        return task, repository, revision

    @staticmethod
    @asynccontextmanager
    async def _github_client(
        context: ToolExecutionContext,
        repository: Repository,
    ):
        token = context.db.scalar(
            select(OAuthAccount.access_token).where(
                OAuthAccount.user_id == context.user_id,
                OAuthAccount.provider == "github",
            ).limit(1)
        )
        if not isinstance(token, str) or not token.strip():
            raise ValueError("The user has no connected GitHub account.")

        async with GitHubClient(token) as client:
            github_repository = await client.get(
                f"/repos/{repository.owner}/{repository.name}"
            )
            if (
                not isinstance(github_repository, dict)
                or github_repository.get("id")
                != repository.github_repo_id
            ):
                raise ValueError("GitHub repository identity mismatch.")
            yield client

    async def search_code(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        task, _, revision = self._get_task_repository(context)
        if task.conversation_id is None:
            raise ValueError("The task conversation is unavailable.")

        retrieval_service = AgentRetrievalService(
            config=AgentRetrievalConfig(
                top_k=arguments["top_k"],
                strict_revision=True,
            ),
            memory_service=self.retrieval_service.memory_service,
        )
        result = await retrieval_service.retrieve(
            context.db,
            user_id=context.user_id,
            conversation_id=task.conversation_id,
            question=arguments["query"],
        )
        if result.indexed_commit_sha != revision:
            raise ValueError("Retrieved context revision mismatch.")

        return {
            "indexed_commit_sha": result.indexed_commit_sha,
            "context": result.context.model_dump(mode="json"),
        }

    async def read_file(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        _, repository, revision = self._get_task_repository(context)
        async with self._github_client(context, repository) as client:
            snapshots = await self.file_context_service.retrieve(
                client,
                owner=repository.owner,
                repo=repository.name,
                commit_sha=revision,
                target_files=[arguments["file_path"]],
            )

        snapshot = snapshots[0]
        if not snapshot.exists or snapshot.content is None:
            raise ValueError("The requested file does not exist.")

        lines = snapshot.content.splitlines()
        start = arguments.get("start_line") or 1
        end = arguments.get("end_line") or len(lines)
        return {
            "file_path": snapshot.file_path,
            "commit_sha": snapshot.commit_sha,
            "start_line": start,
            "end_line": min(end, len(lines)),
            "content": "\n".join(lines[start - 1 : end]),
        }

    def find_symbol(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        task, _, revision = self._get_task_repository(context)
        statement = (
            select(CodeSymbol, CodeFile.path)
            .join(CodeFile, CodeFile.id == CodeSymbol.code_file_id)
            .where(CodeFile.repository_id == task.repository_id)
            .where(
                CodeSymbol.name.ilike(
                    f"%{arguments['symbol_name']}%"
                )
                | CodeSymbol.qualified_name.ilike(
                    f"%{arguments['symbol_name']}%"
                )
            )
            .order_by(CodeFile.path, CodeSymbol.start_line)
            .limit(50)
        )
        if arguments.get("file_path"):
            statement = statement.where(
                CodeFile.path == arguments["file_path"]
            )

        matches = context.db.execute(statement).all()
        return {
            "indexed_commit_sha": revision,
            "matches": [
                {
                    "name": symbol.name,
                    "qualified_name": symbol.qualified_name,
                    "kind": symbol.kind,
                    "file_path": path,
                    "start_line": symbol.start_line,
                    "end_line": symbol.end_line,
                    "signature": symbol.signature,
                }
                for symbol, path in matches
            ],
        }

    def get_dependencies(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        task, _, revision = self._get_task_repository(context)
        source = aliased(CodeFile)
        target = aliased(CodeFile)
        statement = (
            select(
                target.path,
                CodeDependency.import_statement,
                CodeDependency.line_number,
            )
            .join(source, source.id == CodeDependency.source_file_id)
            .join(target, target.id == CodeDependency.target_file_id)
            .where(
                source.repository_id == task.repository_id,
                source.path == arguments["file_path"],
            )
            .order_by(target.path, CodeDependency.line_number)
        )
        dependencies = context.db.execute(statement).all()
        return {
            "indexed_commit_sha": revision,
            "file_path": arguments["file_path"],
            "dependencies": [
                {
                    "file_path": path,
                    "import_statement": import_statement,
                    "line_number": line_number,
                }
                for path, import_statement, line_number in dependencies
            ],
        }

    async def generate_patch(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        self._get_task_repository(context)
        request = CodeGenerationRequest(
            task_id=context.task_id,
            step_id=context.step_id,
            target_files=arguments["target_files"],
        )
        async with self._github_client_for_task(context) as (
            repository,
            client,
        ):
            result = await self.patch_generation_service.generate(
                context.db,
                user_id=context.user_id,
                request=request,
                github_client=client,
            )
        return result.model_dump(mode="json")

    @asynccontextmanager
    async def _github_client_for_task(
        self,
        context: ToolExecutionContext,
    ):
        _, repository, _ = self._get_task_repository(context)
        async with self._github_client(context, repository) as client:
            yield repository, client

    async def run_tests(
        self,
        *,
        context: ToolExecutionContext,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        task, _, _ = self._get_task_repository(context)
        patch_ids = list(
            context.db.scalars(
                select(AgentPatch.id)
                .where(
                    AgentPatch.task_id == task.id,
                    AgentPatch.status.in_(("proposed", "accepted")),
                )
                .order_by(AgentPatch.file_path, AgentPatch.id)
            ).all()
        )
        if not patch_ids:
            raise ValueError(
                "Generate a patch before running repository tests."
            )

        request = AgentExecutionRequest(patch_ids=patch_ids)
        async with self._github_client_for_task(context) as (
            repository,
            client,
        ):
            result = await self.execution_orchestrator.execute(
                context.db,
                user_id=context.user_id,
                task_id=context.task_id,
                request=request,
                github_client=client,
                test_files=(
                    arguments["test_files"]
                    if arguments["scope"] == "targeted"
                    else None
                ),
            )
        return result.model_dump(mode="json")


def get_agent_tool_executor() -> ToolExecutor:
    return ToolExecutor(handlers=AgentToolHandlers().as_mapping())

import json

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import (
    AsyncMock,
    Mock,
)
from uuid import uuid4

import pytest

from app.schemas.agent_codegen import (
    CodeGenerationRequest,
    FileSnapshot,
)

from app.services.agent.code_generation_service import (
    CodeGenerationService,
    InvalidGeneratedCodeError,
    InvalidCodeGenerationRequestError,
    CodeGenerationRevisionError,
)

from app.services.agent.code_generation_prompt_builder import (
    CodeGenerationPromptBuilder,
)

from app.services.agent.conversation_service import (
    ConversationService,
)

from app.services.agent.retrieval_service import (
    AgentRetrievalService,
)

from app.services.ai.providers.base import LLMResponse


COMMIT_SHA = "a" * 40
FILE_PATH = "app/auth.py"


def make_response(
    path=FILE_PATH,
    operation="modify",
    content="def authenticate():\n    return True\n",
):

    return LLMResponse(
        content=json.dumps({
            "summary": "Update authentication",
            "changes": [
                {
                    "file_path": path,
                    "operation": operation,
                    "description": "Add validation",
                    "content": content,
                }
            ],
        }),
        provider="openai",
        model="test-model",
        input_tokens=100,
        output_tokens=50,
        finish_reason="stop",
    )


@pytest.fixture
def dependencies(monkeypatch):

    task_id = uuid4()
    step_id = uuid4()
    conversation_id = uuid4()

    step = SimpleNamespace(
        id=step_id,
        step_number=1,
        status="pending",
        title="Update authentication",
        description="Add validation",
        tool_name="generate_patch",
        tool_arguments={
            "instruction": "Add validation",
            "target_files": [FILE_PATH],
        },
        source_ids=[],
    )

    stored_plan = SimpleNamespace(
        task_id=task_id,
        conversation_id=conversation_id,
        repository_id=1,
        task="Improve authentication",
        status="queued",
        steps=[step],
        plan=SimpleNamespace(
            indexed_commit_sha=COMMIT_SHA,
            revision_filter_applied=True,
            plan=SimpleNamespace(
                objective="Improve authentication",
                requirements=["Validate tokens"],
                steps=[step],
            ),
        ),
    )

    repository = SimpleNamespace(
        id=1,
        github_repo_id=123,
        owner="test-owner",
        name="test-repo",
    )

    db = Mock()
    db.scalar.return_value = repository

    plan_service = Mock()
    plan_service.get_plan.return_value = stored_plan

    retrieval_service = Mock()

    retrieval_service.retrieve = AsyncMock(
        return_value=SimpleNamespace(
            repository_id=1,
            conversation_id=conversation_id,
            indexed_commit_sha=COMMIT_SHA,
            revision_filter_applied=True,
            context=SimpleNamespace(
                context="Authentication context",
            ),
        )
    )

    snapshot = FileSnapshot(
        file_path=FILE_PATH,
        exists=True,
        commit_sha=COMMIT_SHA,
        blob_sha="b" * 40,
        content_hash="c" * 64,
        content="def authenticate():\n    pass\n",
    )

    file_service = Mock()

    file_service._repository_path.return_value = (
        "/repos/test-owner/test-repo"
    )

    file_service.retrieve = AsyncMock(
        return_value=(snapshot,)
    )

    gateway = Mock()

    gateway.generate = AsyncMock(
        return_value=make_response()
    )

    github_client = AsyncMock()

    github_client.get.return_value = {
        "id": 123,
    }

    revision_mock = Mock(
        return_value=COMMIT_SHA
    )

    monkeypatch.setattr(
        AgentRetrievalService,
        "_get_indexed_revision",
        revision_mock,
    )

    monkeypatch.setattr(
        ConversationService,
        "get_active_conversation",
        Mock(
            return_value=SimpleNamespace(
                repository_id=1,
            )
        ),
    )

    service = CodeGenerationService(
        plan_service=plan_service,
        file_context_service=file_service,
        retrieval_service=retrieval_service,
        prompt_builder=CodeGenerationPromptBuilder(
            max_total_tokens=16000,
            max_output_tokens=4096,
        ),
        llm_gateway=gateway,
    )

    request = CodeGenerationRequest(
        task_id=task_id,
        step_id=step_id,
        target_files=[FILE_PATH],
    )

    return SimpleNamespace(
        service=service,
        db=db,
        request=request,
        stored_plan=stored_plan,
        step=step,
        gateway=gateway,
        github_client=github_client,
        retrieval_service=retrieval_service,
        file_service=file_service,
        revision_mock=revision_mock,
    )


async def generate(dependencies):

    return await dependencies.service.generate(
        dependencies.db,
        user_id=1,
        request=dependencies.request,
        github_client=dependencies.github_client,
    )


@pytest.mark.asyncio
async def test_generate_code(dependencies):

    result = await generate(dependencies)

    assert result.repository_id == 1
    assert len(result.changes) == 1

    change = result.changes[0]

    assert change.file_path == FILE_PATH
    assert change.operation == "modify"
    assert "pass" in change.original_content
    assert "return True" in change.proposed_content

    dependencies.gateway.generate.assert_awaited_once()


@pytest.mark.asyncio
async def test_no_database_writes(dependencies):

    await generate(dependencies)

    dependencies.db.add.assert_not_called()
    dependencies.db.flush.assert_not_called()
    dependencies.db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_unauthorized_generated_file(dependencies):

    dependencies.gateway.generate.return_value = (
        make_response(
            path="app/other.py",
        )
    )

    with pytest.raises(InvalidGeneratedCodeError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_invalid_operation(dependencies):

    dependencies.gateway.generate.return_value = (
        make_response(
            operation="create",
        )
    )

    with pytest.raises(InvalidGeneratedCodeError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_invalid_json(dependencies):

    dependencies.gateway.generate.return_value = replace(
        make_response(),
        content="Invalid JSON",
    )

    with pytest.raises(InvalidGeneratedCodeError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_truncated_response(dependencies):

    dependencies.gateway.generate.return_value = replace(
        make_response(),
        finish_reason="length",
    )

    with pytest.raises(InvalidGeneratedCodeError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_invalid_step(dependencies):

    dependencies.step.tool_name = "run_tests"

    with pytest.raises(
        InvalidCodeGenerationRequestError
    ):

        await generate(dependencies)

    dependencies.gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancelled_task(dependencies):

    dependencies.stored_plan.status = "cancelled"

    with pytest.raises(
        InvalidCodeGenerationRequestError
    ):

        await generate(dependencies)

    dependencies.gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_revision_mismatch(dependencies):

    dependencies.revision_mock.return_value = (
        "d" * 40
    )

    with pytest.raises(CodeGenerationRevisionError):

        await generate(dependencies)

    dependencies.gateway.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_revision_changed_during_generation(
    dependencies,
):

    dependencies.revision_mock.side_effect = [
        COMMIT_SHA,
        "d" * 40,
    ]

    with pytest.raises(CodeGenerationRevisionError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_no_changes(dependencies):

    dependencies.gateway.generate.return_value = (
        make_response(
            content="def authenticate():\n    pass\n",
        )
    )

    with pytest.raises(InvalidGeneratedCodeError):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_target_outside_plan(dependencies):

    dependencies.request = CodeGenerationRequest(
        task_id=dependencies.request.task_id,
        step_id=dependencies.request.step_id,
        target_files=["app/other.py"],
    )

    with pytest.raises(
        InvalidCodeGenerationRequestError
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_github_repository_mismatch(
    dependencies,
):

    dependencies.github_client.get.return_value = {
        "id": 999,
    }

    with pytest.raises(
        InvalidCodeGenerationRequestError
    ):

        await generate(dependencies)


@pytest.mark.asyncio
async def test_create_new_file(dependencies):

    dependencies.file_service.retrieve.return_value = (
        FileSnapshot(
            file_path=FILE_PATH,
            exists=False,
            commit_sha=COMMIT_SHA,
        ),
    )

    dependencies.gateway.generate.return_value = (
        make_response(
            operation="create",
        )
    )

    result = await generate(dependencies)

    assert result.changes[0].operation == "create"
    assert result.changes[0].original_content is None
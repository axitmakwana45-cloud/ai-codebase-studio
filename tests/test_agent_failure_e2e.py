from datetime import datetime, timezone
from uuid import uuid4

import pytest

import app.models

from app.models.agent_approval import AgentApproval
from app.models.agent_execution import AgentExecution
from app.models.agent_patch import AgentPatch
from app.models.agent_step import AgentStep
from app.models.agent_task import AgentTask
from app.models.repository import Repository
from app.models.user import Usermodel
from app.schemas.agent_approval import ApprovalCreateRequest
from app.schemas.agent_patch import (
    FileValidationResult,
    PatchReviewMetadata,
    PatchStatistics,
)
from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalVerificationError,
)
from app.services.agent.conversation_service import ConversationService
from app.services.agent.patch_fingerprint import calculate_patch_fingerprint
from app.services.agent.patch_persistence_service import PatchPersistenceService


def test_failed_execution_cannot_enter_approval_or_github_workflow(db_session):
    unique_id = uuid4().hex
    user = Usermodel(
        github_id=(uuid4().int % 2_000_000_000) + 1,
        github_login=f"failure_{unique_id}",
        email=f"{unique_id}@example.com",
    )
    db_session.add(user)
    db_session.flush()

    repository = Repository(
        user_id=user.id,
        github_repo_id=uuid4().int % (2**63 - 1),
        owner=user.github_login,
        name=f"repo_{unique_id}",
        full_name=f"{user.github_login}/repo_{unique_id}",
        default_branch="main",
        private=True,
        html_url=f"https://github.com/{user.github_login}/repo_{unique_id}",
    )
    db_session.add(repository)
    db_session.flush()

    conversation = ConversationService().create_conversation(
        db_session,
        user_id=user.id,
        repository_id=repository.id,
    )
    task = AgentTask(
        user_id=user.id,
        repository_id=repository.id,
        conversation_id=conversation.id,
        title="Create example",
        prompt="Create the example file",
        status="completed",
        plan_data={"indexed_commit_sha": "a" * 40},
    )
    db_session.add(task)
    db_session.flush()

    step = AgentStep(
        task_id=task.id,
        step_number=1,
        step_type="generate_patch",
        status="completed",
        input_data={
            "tool_arguments": {
                "instruction": "Create example",
                "target_files": ["app/example.py"],
            }
        },
    )
    db_session.add(step)
    db_session.flush()

    metadata = PatchReviewMetadata(
        summary="Create example",
        statistics=PatchStatistics(additions=1, deletions=0),
        validation=FileValidationResult(
            file_path="app/example.py",
            conflict_free=True,
            syntax_status="passed",
        ),
        provider="openai",
        model="test-model",
    )
    patch = AgentPatch(
        task_id=task.id,
        step_id=step.id,
        file_path="app/example.py",
        operation="create",
        status="proposed",
        base_commit_sha="a" * 40,
        description="Create example",
        original_content=None,
        proposed_content="value = 1\n",
        original_content_hash=None,
        original_blob_sha=None,
        diff=(
            "--- /dev/null\n"
            "+++ b/app/example.py\n"
            "@@ -0,0 +1 @@\n"
            "+value = 1\n"
        ),
        patch_metadata=metadata.model_dump(mode="json"),
    )
    db_session.add(patch)
    db_session.flush()

    stored_patch = PatchPersistenceService().get_patch(
        db_session,
        user_id=user.id,
        patch_id=patch.id,
    )
    execution = AgentExecution(
        task_id=task.id,
        patch_ids=[str(patch.id)],
        base_commit_sha="a" * 40,
        patch_hash=calculate_patch_fingerprint([stored_patch]),
        status="failed",
        exit_code=1,
        stdout="1 failed",
        stderr="assertion failed",
        duration_seconds=0.1,
        output_truncated=False,
        completed_at=datetime.now(timezone.utc),
    )
    db_session.add(execution)
    db_session.flush()

    with pytest.raises(ApprovalVerificationError):
        ApprovalService().create_approval(
            db_session,
            user_id=user.id,
            task_id=task.id,
            request=ApprovalCreateRequest(
                execution_id=execution.id,
            ),
        )

    assert db_session.query(AgentApproval).count() == 0

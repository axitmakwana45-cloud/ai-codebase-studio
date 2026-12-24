from uuid import uuid4

import pytest

from app.models.code_file import CodeFile
from app.models.code_index_state import CodeIndexState
from app.models.code_symbol import CodeSymbol
from app.models.agent_step import AgentStep
from app.models.agent_task import AgentTask
from app.models.repository import Repository
from app.models.user import Usermodel
from app.schemas.agent_plan import ExecutionPlan
from app.services.agent.agent_runner import (
    get_agent_execution_runner,
)
from app.services.agent.plan_validator import PlanValidator


@pytest.mark.asyncio
async def test_validated_plan_step_runs_through_default_worker(
    db_session,
):
    unique_id = uuid4().hex
    user = Usermodel(
        github_id=(uuid4().int % 2_000_000_000) + 1,
        github_login=f"coding_{unique_id}",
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

    indexed_commit_sha = "a" * 40
    db_session.add(
        CodeIndexState(
            repository_id=repository.id,
            indexed_commit_sha=indexed_commit_sha,
            status="completed",
        )
    )
    code_file = CodeFile(
        repository_id=repository.id,
        path="app/auth.py",
        language="python",
        content_hash="b" * 64,
    )
    db_session.add(code_file)
    db_session.flush()
    db_session.add(
        CodeSymbol(
            code_file_id=code_file.id,
            symbol_id="c" * 64,
            kind="function",
            name="authenticate",
            qualified_name="authenticate",
            signature="def authenticate()",
            start_line=1,
            end_line=2,
        )
    )

    plan = ExecutionPlan.model_validate({
        "title": "Inspect authentication",
        "objective": "Read the authentication module",
        "requirements": ["Inspect app/auth.py"],
        "steps": [{
            "step_number": 1,
            "title": "Find authentication symbol",
            "description": "Locate the authentication function.",
            "tool_name": "find_symbol",
            "tool_arguments": {"symbol_name": "authenticate"},
            "source_ids": [],
        }],
        "assumptions": [],
        "risks": [],
    })
    validated_plan = PlanValidator().validate(
        plan,
        max_steps=5,
        available_source_ids=(),
    )
    task = AgentTask(
        user_id=user.id,
        repository_id=repository.id,
        title=validated_plan.title,
        prompt="Inspect authentication",
        plan_data={
            "indexed_commit_sha": indexed_commit_sha,
            "plan": validated_plan.model_dump(mode="json"),
        },
        status="queued",
    )
    db_session.add(task)
    db_session.flush()

    planned_step = validated_plan.steps[0]
    step = AgentStep(
        task_id=task.id,
        step_number=planned_step.step_number,
        step_type=planned_step.tool_name,
        status="pending",
        input_data={
            "title": planned_step.title,
            "description": planned_step.description,
            "tool_name": planned_step.tool_name,
            "tool_arguments": planned_step.tool_arguments,
            "source_ids": planned_step.source_ids,
        },
    )
    db_session.add(step)
    db_session.flush()

    runner = get_agent_execution_runner()
    result = await runner.run(
        db=db_session,
        task_id=task.id,
        user_id=user.id,
    )

    db_session.refresh(task)
    db_session.refresh(step)

    assert result["status"] == "completed"
    assert result["steps_executed"] == 1
    assert task.status == "completed"
    assert step.status == "completed"
    assert step.output_data["tool_name"] == "find_symbol"
    assert step.output_data["output"]["matches"] == [{
        "name": "authenticate",
        "qualified_name": "authenticate",
        "kind": "function",
        "file_path": "app/auth.py",
        "start_line": 1,
        "end_line": 2,
        "signature": "def authenticate()",
    }]

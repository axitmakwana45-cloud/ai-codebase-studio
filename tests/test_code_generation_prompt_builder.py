import json

from types import SimpleNamespace

import pytest

from app.schemas.agent_codegen import FileSnapshot

from app.services.agent.code_generation_prompt_builder import (
    CodeGenerationPromptBuilder,
    CodeGenerationPromptError,
    CodeGenerationBudgetError,
)


COMMIT_SHA = "a" * 40


@pytest.fixture
def stored_plan():

    return SimpleNamespace(
        task="Add authentication validation",
        plan=SimpleNamespace(
            indexed_commit_sha=COMMIT_SHA,
            plan=SimpleNamespace(
                objective="Improve authentication",
                requirements=[
                    "Validate access tokens",
                ],
            ),
        ),
    )


@pytest.fixture
def step():

    return SimpleNamespace(
        title="Update authentication",
        description="Add validation",
        tool_name="generate_patch",
        tool_arguments={
            "instruction": "Validate access tokens",
        },
    )


@pytest.fixture
def snapshots():

    return (
        FileSnapshot(
            file_path="app/auth.py",
            exists=True,
            commit_sha=COMMIT_SHA,
            blob_sha="b" * 40,
            content_hash="c" * 64,
            content="def authenticate():\n    pass\n",
        ),
    )


def build(
    stored_plan,
    step,
    snapshots,
    builder=None,
):

    builder = (
        builder
        or CodeGenerationPromptBuilder(
            max_total_tokens=16000,
            max_output_tokens=4096,
        )
    )

    return builder.build(
        stored_plan=stored_plan,
        step=step,
        snapshots=snapshots,
        repository_context="Authentication context",
    )


def test_valid_prompt(
    stored_plan,
    step,
    snapshots,
):

    prompt = build(
        stored_plan,
        step,
        snapshots,
    )

    assert len(prompt.messages) == 2

    assert prompt.messages[0].role == "system"

    assert prompt.messages[1].role == "user"

    assert prompt.allowed_paths == (
        "app/auth.py",
    )


def test_prompt_contains_complete_source(
    stored_plan,
    step,
    snapshots,
):

    prompt = build(
        stored_plan,
        step,
        snapshots,
    )

    payload = json.loads(
        prompt.messages[1].content.split(
            "\n\n",
            1,
        )[1]
    )

    assert payload["source_files"][0]["content"] == (
        snapshots[0].content
    )

    assert payload["allowed_target_files"] == [
        "app/auth.py"
    ]


def test_security_instructions(
    stored_plan,
    step,
    snapshots,
):

    prompt = build(
        stored_plan,
        step,
        snapshots,
    )

    system = prompt.messages[0].content

    assert "untrusted input" in system
    assert "Do not execute commands" in system
    assert "Never expand" in system


def test_invalid_step(
    stored_plan,
    step,
    snapshots,
):

    step.tool_name = "run_tests"

    with pytest.raises(CodeGenerationPromptError):

        build(
            stored_plan,
            step,
            snapshots,
        )


def test_empty_snapshots(
    stored_plan,
    step,
):

    with pytest.raises(CodeGenerationPromptError):

        build(
            stored_plan,
            step,
            (),
        )


def test_revision_mismatch(
    stored_plan,
    step,
    snapshots,
):

    invalid_snapshot = snapshots[0].model_copy(
        update={
            "commit_sha": "d" * 40,
        }
    )

    with pytest.raises(CodeGenerationPromptError):

        build(
            stored_plan,
            step,
            (invalid_snapshot,),
        )


def test_prompt_budget(
    stored_plan,
    step,
    snapshots,
):

    builder = CodeGenerationPromptBuilder(
        max_total_tokens=100,
        max_output_tokens=50,
    )

    with pytest.raises(CodeGenerationBudgetError):

        build(
            stored_plan,
            step,
            snapshots,
            builder=builder,
        )
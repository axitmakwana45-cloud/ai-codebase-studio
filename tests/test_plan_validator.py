import pytest

from app.schemas.agent_plan import ExecutionPlan

from app.services.agent.plan_validator import (
    PlanValidator,
    PlanValidationError,
)

@pytest.fixture
def validator():

    return PlanValidator()

@pytest.fixture
def payload():

    return {
        "title": "Fix authentication bug",

        "objective": "Improve authentication",

        "requirements": [
            "Inspect authentication",
            "Fix reported issue",
        ],

        "steps": [
            {
                "step_number": 1,
                "title": "Search code",
                "description": "Find authentication.",
                "tool_name": "search_code",
                "tool_arguments": {
                    "query": "authentication",
                },
                "source_ids": ["source_1"],
            },
            {
                "step_number": 2,
                "title": "Prepare fix",
                "description": "Prepare code patch.",
                "tool_name": "generate_patch",
                "tool_arguments": {
                    "instruction": "Fix authentication",
                    "target_files": ["app/auth.py"],
                },
                "source_ids": [],
            },
        ],

        "assumptions": [],

        "risks": [],
    }

def validate(validator, payload, max_steps=20):

    plan = ExecutionPlan.model_validate(payload)

    return validator.validate(
        plan,
        max_steps=max_steps,
        available_source_ids=("source_1",),
    )

def test_valid_plan(validator, payload):

    result = validate(
        validator,
        payload,
    )

    assert len(result.steps) == 2

    assert (
        result.steps[0].tool_arguments["top_k"]
        == 8
    )

def test_unknown_tool(validator, payload):

    payload["steps"][0]["tool_name"] = (
        "execute_shell"
    )

    with pytest.raises(PlanValidationError):

        validate(validator, payload)

def test_invalid_arguments(validator, payload):

    payload["steps"][0]["tool_arguments"] = {
        "query": "",
    }

    with pytest.raises(PlanValidationError):

        validate(validator, payload)

def test_unknown_source(validator, payload):

    payload["steps"][0]["source_ids"] = [
        "source_999"
    ]

    with pytest.raises(
        PlanValidationError,
        match="unknown source",
    ):

        validate(validator, payload)

def test_maximum_steps(validator, payload):

    with pytest.raises(
        PlanValidationError,
        match="maximum allowed steps",
    ):

        validate(
            validator,
            payload,
            max_steps=1,
        )

@pytest.mark.parametrize(
    "max_steps",
    [0, -1, True, "20"],
)
def test_invalid_step_limit(
    validator,
    payload,
    max_steps,
):

    with pytest.raises(PlanValidationError):

        validate(
            validator,
            payload,
            max_steps=max_steps,
        )

def test_original_plan_not_mutated(
    validator,
    payload,
):

    original = ExecutionPlan.model_validate(
        payload
    )

    result = validator.validate(
        original,
        max_steps=20,
        available_source_ids=("source_1",),
    )

    assert "top_k" not in (
        original.steps[0].tool_arguments
    )

    assert (
        result.steps[0].tool_arguments["top_k"]
        == 8
    )

def test_path_traversal_rejected(
    validator,
    payload,
):

    payload["steps"][0]["tool_name"] = (
        "read_file"
    )

    payload["steps"][0]["tool_arguments"] = {
        "file_path": "../secret.txt",
    }

    with pytest.raises(PlanValidationError):

        validate(validator, payload)
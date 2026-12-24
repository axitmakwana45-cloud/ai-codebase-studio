
import json

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.schemas.agent_execution import (
    TestExecutionResult as ExecutionResult,
)

from app.services.agent.failure_analysis_service import (
    FailureAnalysisService,
    FailureAnalysisError,
    InvalidFailureAnalysisError,
)

@pytest.fixture
def gateway():

    return SimpleNamespace(
        generate=AsyncMock()
    )

@pytest.fixture
def context():

    return SimpleNamespace(
        user_id=1,
        patches=[
            SimpleNamespace(
                file_path="calculator.py"
            )
        ],
    )

@pytest.fixture
def failed_result():

    return ExecutionResult(
        status="failed",
        exit_code=1,
        stdout="AssertionError: assert 2 == 6",
        duration_seconds=1.5,
    )

@pytest.mark.asyncio
async def test_analyze_failure(
    gateway,
    context,
    failed_result,
):

    gateway.generate.return_value = SimpleNamespace(
        content=json.dumps({
            "summary": "Test failed",
            "root_cause": "Incorrect arithmetic",
            "suggested_fix": "Review addition logic",
            "affected_files": ["calculator.py"],
        })
    )

    service = FailureAnalysisService(gateway)

    result = await service.analyze(
        MagicMock(),
        user_id=1,
        context=context,
        result=failed_result,
    )

    assert result.summary == "Test failed"

    assert result.affected_files == [
        "calculator.py"
    ]

    gateway.generate.assert_awaited_once()

@pytest.mark.asyncio
async def test_skip_passed_execution(
    gateway,
    context,
):

    service = FailureAnalysisService(gateway)

    result = await service.analyze(
        MagicMock(),
        user_id=1,
        context=context,
        result=ExecutionResult(
            status="passed",
            exit_code=0,
            duration_seconds=1,
        ),
    )

    assert result is None

    gateway.generate.assert_not_called()

@pytest.mark.asyncio
async def test_invalid_ai_response(
    gateway,
    context,
    failed_result,
):

    gateway.generate.return_value = SimpleNamespace(
        content="Invalid JSON response"
    )

    service = FailureAnalysisService(gateway)

    with pytest.raises(
        InvalidFailureAnalysisError
    ):

        await service.analyze(
            MagicMock(),
            user_id=1,
            context=context,
            result=failed_result,
        )

@pytest.mark.asyncio
async def test_cross_user_rejected(
    gateway,
    context,
    failed_result,
):

    service = FailureAnalysisService(gateway)

    with pytest.raises(FailureAnalysisError):

        await service.analyze(
            MagicMock(),
            user_id=2,
            context=context,
            result=failed_result,
        )

    gateway.generate.assert_not_called()

def test_parse_fenced_json():

    content = (
        '```json\n'
        '{"summary":"Failed",'
        '"root_cause":"Unknown",'
        '"suggested_fix":"Inspect logs"}'
        '\n```'
    )

    result = FailureAnalysisService._parse_response(
        content
    )

    assert result.summary == "Failed"

def test_missing_required_fields():

    with pytest.raises(
        InvalidFailureAnalysisError
    ):

        FailureAnalysisService._parse_response(
            '{"summary":"Failed"}'
        )

def test_redact_credentials():

    result = FailureAnalysisService._redact(
        "password=mysecret "
        "Authorization: Bearer private-token"
    )

    assert "mysecret" not in result
    assert "private-token" not in result
    assert "[REDACTED]" in result

def test_log_context_limit(
    gateway,
    context,
    failed_result,
):

    failed_result.stdout = "x" * 50000

    service = FailureAnalysisService(gateway)

    messages = service._build_messages(
        context=context,
        result=failed_result,
    )

    payload = json.loads(
        messages[1].content
    )

    assert len(payload["stdout"]) == 12000
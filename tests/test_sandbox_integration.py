import os
from types import SimpleNamespace

import pytest

from app.services.agent.test_runner_service import TestRunnerService


@pytest.mark.skipif(
    os.getenv("RUN_DOCKER_TESTS") != "1",
    reason="Docker integration tests disabled",
)
@pytest.mark.asyncio
async def test_empty_repository_test_suite_returns_pytest_exit_code_5(
    tmp_path,
):
    workspace = SimpleNamespace(root=tmp_path)

    result = await TestRunnerService().run(
        workspace=workspace,
    )

    assert result.status == "error"
    assert result.exit_code == 5


import asyncio
import os

from types import SimpleNamespace

import pytest

from app.services.agent.test_runner_service import (
    TestRunnerService,
    OutputBuffer,
    TestRunnerError as RunnerError,
)


@pytest.fixture
def workspace(tmp_path):

    return SimpleNamespace(
        root=tmp_path,
    )


def test_output_buffer():

    buffer = OutputBuffer(
        max_bytes=10,
    )

    buffer.append(b"hello")

    assert buffer.text() == "hello"
    assert buffer.truncated is False


def test_output_truncation():

    buffer = OutputBuffer(
        max_bytes=5,
    )

    buffer.append(b"hello world")

    assert buffer.text() == "hello"
    assert buffer.truncated is True


def test_output_multiple_chunks():

    buffer = OutputBuffer(
        max_bytes=5,
    )

    buffer.append(b"abc")
    buffer.append(b"def")

    assert buffer.text() == "abcde"
    assert buffer.truncated is True


def test_docker_security_flags(workspace):

    command = TestRunnerService()._build_command(
        workspace=workspace,
        container_name="test-sandbox",
    )

    assert command[:2] == [
        "docker",
        "run",
    ]

    assert "--rm" in command
    assert "--read-only" in command
    assert "--privileged" not in command

    assert command[
        command.index("--network") + 1
    ] == "none"

    assert command[
        command.index("--cap-drop") + 1
    ] == "ALL"

    assert command[
        command.index("--user") + 1
    ] == "10001:10001"

    assert command[
        command.index("--pull") + 1
    ] == "never"

    mount = command[
        command.index("--mount") + 1
    ]

    assert mount.endswith(
        "target=/source,readonly"
    )


def test_fixed_test_command(workspace):

    command = TestRunnerService()._build_command(
        workspace=workspace,
        container_name="test-sandbox",
    )

    assert command[
        command.index("--entrypoint") + 1
    ] == "python"

    assert "-I" in command
    assert "pytest" in command[-1]


def test_targeted_test_paths_are_validated(workspace):
    test_file = workspace.root / "tests" / "test_auth.py"
    test_file.parent.mkdir()
    test_file.write_text("def test_auth(): pass\n", encoding="utf-8")

    command = TestRunnerService()._build_command(
        workspace=workspace,
        container_name="test-sandbox",
        test_files=["tests/test_auth.py"],
    )

    env_value = command[
        command.index("--env") + 1
    ]
    assert env_value == 'AGENT_TEST_FILES=["tests/test_auth.py"]'

    with pytest.raises(
        RunnerError,
        match="Invalid targeted test file path",
    ):
        TestRunnerService()._build_command(
            workspace=workspace,
            container_name="test-sandbox",
            test_files=["../outside.py"],
        )


@pytest.mark.asyncio
async def test_stream_output_capture():

    stream = asyncio.StreamReader()

    stream.feed_data(b"test output")
    stream.feed_eof()

    buffer = OutputBuffer(
        max_bytes=100,
    )

    await TestRunnerService._read_stream(
        stream,
        buffer,
    )

    assert buffer.text() == "test output"


# ==========================================
# Real Docker integration tests
# ==========================================

docker_required = pytest.mark.skipif(
    os.getenv("RUN_DOCKER_TESTS") != "1",
    reason="Docker integration tests disabled",
)


@docker_required
@pytest.mark.asyncio
async def test_real_docker_pass(workspace):

    test_file = (
        workspace.root / "test_example.py"
    )

    test_file.write_text(
        "def test_add():\n"
        "    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )

    result = await TestRunnerService().run(
        workspace=workspace,
    )

    assert result.status == "passed", (
        result.stdout + result.stderr
    )

    assert result.exit_code == 0


@docker_required
@pytest.mark.asyncio
async def test_real_docker_failure(workspace):

    test_file = (
        workspace.root / "test_example.py"
    )

    test_file.write_text(
        "def test_add():\n"
        "    assert 2 + 2 == 5\n",
        encoding="utf-8",
    )

    result = await TestRunnerService().run(
        workspace=workspace,
    )

    assert result.status == "failed", (
        result.stdout + result.stderr
    )

    assert result.exit_code == 1


@docker_required
@pytest.mark.asyncio
async def test_real_docker_runs_only_targeted_tests(workspace):
    selected = workspace.root / "test_selected.py"
    selected.write_text(
        "def test_selected():\n"
        "    assert True\n",
        encoding="utf-8",
    )
    ignored = workspace.root / "test_ignored.py"
    ignored.write_text(
        "def test_ignored():\n"
        "    assert False\n",
        encoding="utf-8",
    )

    result = await TestRunnerService().run(
        workspace=workspace,
        test_files=["test_selected.py"],
    )

    assert result.status == "passed", result.stdout + result.stderr
    assert "1 passed" in result.stdout
    assert "test_ignored" not in result.stdout


@docker_required
@pytest.mark.asyncio
async def test_real_docker_timeout(workspace):

    test_file = (
        workspace.root / "test_timeout.py"
    )

    test_file.write_text(
        "import time\n\n"
        "def test_wait():\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )

    service = TestRunnerService()

    service.settings = (
        service.settings.model_copy(
            update={
                "AGENT_EXECUTION_TIMEOUT_SECONDS": 10,
            }
        )
    )

    result = await service.run(
        workspace=workspace,
    )

    assert result.status == "timed_out"


@docker_required
@pytest.mark.asyncio
async def test_real_docker_host_isolation(workspace):

    test_file = (
        workspace.root / "test_isolation.py"
    )

    test_file.write_text(
        "from pathlib import Path\n"
        "import os\n"
        "import pytest\n\n"
        "def test_isolation():\n"
        "    assert os.getuid() != 0\n"
        "    with pytest.raises(OSError):\n"
        "        Path('/source/blocked.txt').write_text('x')\n"
        "    Path('container_only.txt').write_text('ok')\n",
        encoding="utf-8",
    )

    result = await TestRunnerService().run(
        workspace=workspace,
    )

    assert result.status == "passed", (
        result.stdout + result.stderr
    )

    assert not (
        workspace.root / "container_only.txt"
    ).exists()

    assert not (
        workspace.root / "blocked.txt"
    ).exists()

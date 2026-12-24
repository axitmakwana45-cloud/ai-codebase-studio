
import asyncio
import json
import time

from uuid import uuid4

from app.core.settings import get_settings

from app.schemas.agent_execution import (
    TestExecutionResult,
)

from app.services.agent.workspace_service import (
    ExecutionWorkspace,
)
from app.services.agent.tool_registry import (
    validate_repository_path,
)


# ==========================================
# Exceptions
# ==========================================

class TestRunnerError(Exception):
    """Base test runner exception."""


class DockerUnavailableError(TestRunnerError):
    """Docker executable is unavailable."""


class SandboxCleanupError(TestRunnerError):
    """Sandbox cleanup could not be confirmed."""


# ==========================================
# Fixed sandbox bootstrap
# ==========================================

SANDBOX_BOOTSTRAP = """
import os
import json
import shutil
import sys

shutil.copytree(
    "/source",
    "/work/repository",
    dirs_exist_ok=False,
)

os.chdir("/work/repository")

test_files = json.loads(
    os.environ.get("AGENT_TEST_FILES", "[]")
)

os.execv(
    sys.executable,
    [
        sys.executable,
        "-m",
        "pytest",
        "-p",
        "pytest_asyncio.plugin",
        "-p",
        "pytest_mock",
        "-q",
        "--tb=short",
        "-p",
        "no:cacheprovider",
        "--",
        *test_files,
    ],
)
"""


# ==========================================
# Bounded output capture
# ==========================================

class OutputBuffer:

    def __init__(self, max_bytes: int):

        self.max_bytes = max_bytes
        self.data = bytearray()
        self.truncated = False

    def append(self, chunk: bytes):

        remaining = max(
            0,
            self.max_bytes - len(self.data),
        )

        self.data.extend(
            chunk[:remaining]
        )

        if len(chunk) > remaining:

            self.truncated = True

    def text(self) -> str:

        return self.data.decode(
            "utf-8",
            errors="replace",
        )


# ==========================================
# Test runner service
# ==========================================

class TestRunnerService:

    __test__ = False

    def __init__(self):

        self.settings = get_settings()

    # ==========================================
    # Build fixed Docker command
    # ==========================================

    def _build_command(
        self,
        *,
        workspace: ExecutionWorkspace,
        container_name: str,
        test_files: list[str] | None = None,
    ) -> list[str]:

        root = workspace.root.resolve()

        if not root.is_dir():

            raise TestRunnerError(
                "Workspace directory is unavailable."
            )

        source_path = str(root)

        if any(
            char in source_path
            for char in (",", '"', "\n", "\r")
        ):

            raise TestRunnerError(
                "Unsupported Docker mount path."
            )

        normalized_test_files = self._validate_test_files(
            root,
            test_files or [],
        )

        memory = (
            f"{self.settings.AGENT_SANDBOX_MEMORY_MB}m"
        )

        return [
            "docker",
            "run",
            "--rm",

            "--name",
            container_name,

            "--pull",
            "never",

            "--network",
            "none",

            "--memory",
            memory,

            "--memory-swap",
            memory,

            "--cpus",
            str(self.settings.AGENT_SANDBOX_CPUS),

            "--pids-limit",
            str(
                self.settings.AGENT_SANDBOX_PIDS_LIMIT
            ),

            "--read-only",

            "--cap-drop",
            "ALL",

            "--security-opt",
            "no-new-privileges:true",

            "--user",
            "10001:10001",

            "--log-driver",
            "none",

            "--tmpfs",
            (
                "/tmp:rw,noexec,nosuid,nodev,"
                "size=64m,mode=1777"
            ),

            "--tmpfs",
            (
                "/work:rw,noexec,nosuid,nodev,"
                "size=256m,mode=1777"
            ),

            "--mount",
            (
                f"type=bind,source={source_path},"
                "target=/source,readonly"
            ),

            "--env",
            (
                "AGENT_TEST_FILES="
                + json.dumps(
                    normalized_test_files,
                    separators=(",", ":"),
                )
            ),

            "--workdir",
            "/work",

            "--entrypoint",
            "python",

            self.settings.AGENT_SANDBOX_IMAGE,

            "-I",
            "-c",
            SANDBOX_BOOTSTRAP,
        ]

    @staticmethod
    def _validate_test_files(
        root,
        test_files: list[str],
    ) -> list[str]:
        if not isinstance(test_files, list) or len(test_files) > 20:
            raise TestRunnerError("Invalid targeted test file list.")

        normalized = []
        seen = set()
        resolved_root = root.resolve()

        for test_file in test_files:
            try:
                path = validate_repository_path(test_file)
            except (TypeError, ValueError) as exc:
                raise TestRunnerError(
                    "Invalid targeted test file path."
                ) from exc

            if path in seen:
                raise TestRunnerError(
                    "Duplicate targeted test file."
                )
            seen.add(path)

            candidate = root.joinpath(*path.split("/"))
            for parent in (candidate, *candidate.parents):
                if parent == root:
                    break
                if parent.is_symlink():
                    raise TestRunnerError(
                        "Symbolic links are not allowed in test paths."
                    )

            if (
                not candidate.resolve().is_relative_to(resolved_root)
                or not candidate.is_file()
            ):
                raise TestRunnerError(
                    "Targeted test file is unavailable."
                )

            normalized.append(path)

        return normalized

    # ==========================================
    # Read process output continuously
    # ==========================================

    @staticmethod
    async def _read_stream(
        stream: asyncio.StreamReader,
        buffer: OutputBuffer,
    ):

        while True:

            chunk = await stream.read(8192)

            if not chunk:

                break

            buffer.append(chunk)

    # ==========================================
    # Stop and remove sandbox
    # ==========================================

    @staticmethod
    async def _remove_container(
        container_name: str,
    ):

        process = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            container_name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )

        try:

            _, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=15,
            )

        except asyncio.TimeoutError as exc:

            process.kill()
            await process.wait()

            raise SandboxCleanupError(
                "Docker cleanup timed out."
            ) from exc

        if process.returncode != 0:

            message = stderr.decode(
                "utf-8",
                errors="replace",
            ).lower()

            # --rm may already have removed it.

            if "no such container" not in message:

                raise SandboxCleanupError(
                    "Unable to confirm sandbox cleanup."
                )

    # ==========================================
    # Execute tests
    # ==========================================

    async def run(
        self,
        *,
        workspace: ExecutionWorkspace,
        test_files: list[str] | None = None,
    ) -> TestExecutionResult:

        container_name = (
            f"agent-sandbox-{uuid4().hex}"
        )

        command = self._build_command(
            workspace=workspace,
            container_name=container_name,
            test_files=test_files,
        )

        started = time.monotonic()

        # Split total output budget across streams.

        output_limit = (
            self.settings
            .AGENT_EXECUTION_MAX_OUTPUT_BYTES
        )

        stdout = OutputBuffer(
            output_limit // 2
        )

        stderr = OutputBuffer(
            output_limit - output_limit // 2
        )

        process = None
        readers = []
        status = "error"
        exit_code = None

        try:

            try:

                process = (
                    await asyncio.create_subprocess_exec(
                        *command,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        stdin=asyncio.subprocess.DEVNULL,
                    )
                )

            except FileNotFoundError as exc:

                raise DockerUnavailableError(
                    "Docker executable was not found."
                ) from exc

            readers = [
                asyncio.create_task(
                    self._read_stream(
                        process.stdout,
                        stdout,
                    )
                ),
                asyncio.create_task(
                    self._read_stream(
                        process.stderr,
                        stderr,
                    )
                ),
            ]

            try:

                await asyncio.wait_for(
                    asyncio.gather(
                        process.wait(),
                        *readers,
                    ),
                    timeout=(
                        self.settings
                        .AGENT_EXECUTION_TIMEOUT_SECONDS
                    ),
                )

                exit_code = process.returncode

                if exit_code == 0:
                    status = "passed"

                elif exit_code == 1:
                    status = "failed"

                elif exit_code == 5:
                    status = "error"

                else:
                    status = "error"

            except asyncio.TimeoutError:

                status = "timed_out"

        finally:

            if process is not None:

                try:

                    if process.returncode is None:

                        try:
                            process.kill()
                        except ProcessLookupError:
                            pass

                        await asyncio.wait_for(
                            process.wait(),
                            timeout=10,
                        )

                finally:

                    try:

                        await self._remove_container(
                            container_name
                        )

                    finally:

                        for reader in readers:

                            if not reader.done():

                                reader.cancel()

                        await asyncio.gather(
                            *readers,
                            return_exceptions=True,
                        )

        return TestExecutionResult(
            status=status,
            exit_code=exit_code,
            stdout=stdout.text(),
            stderr=stderr.text(),
            duration_seconds=round(
                time.monotonic() - started,
                3,
            ),
            output_truncated=(
                stdout.truncated
                or stderr.truncated
            ),
        )


def get_test_runner_service():

    return TestRunnerService()

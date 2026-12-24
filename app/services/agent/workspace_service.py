
import base64
import binascii
import hashlib
import re
import tempfile

from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4
from collections.abc import AsyncIterator

from app.core.settings import get_settings

from app.schemas.agent_execution import (
    ExecutionContext,
    WorkspaceInfo,
)

from app.services.github.client import GitHubClient

from app.services.agent.file_context_service import (
    FileContextService,
)


# ==========================================
# Exceptions
# ==========================================

class WorkspaceError(Exception):
    """Base workspace exception."""


class WorkspaceSecurityError(WorkspaceError):
    """Unsafe repository snapshot."""


class WorkspaceLimitError(WorkspaceError):
    """Workspace limit exceeded."""


class WorkspaceSnapshotError(WorkspaceError):
    """Repository snapshot could not be verified."""


# ==========================================
# Internal workspace
# ==========================================

@dataclass(frozen=True)
class ExecutionWorkspace:

    root: Path

    info: WorkspaceInfo


# ==========================================
# Workspace service
# ==========================================

class WorkspaceService:

    REGULAR_FILE_MODES = {
        "100644",
        "100755",
    }

    RESERVED_NAMES = {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }

    def __init__(self):

        self.settings = get_settings()
        self.file_context = FileContextService()

    # ==========================================
    # Validate Git SHA
    # ==========================================

    @staticmethod
    def _validate_sha(value):

        if (
            not isinstance(value, str)
            or not re.fullmatch(r"[0-9a-f]{40}", value)
        ):
            raise WorkspaceSnapshotError(
                "Invalid Git object SHA."
            )

        return value

    # ==========================================
    # Filesystem path security
    # ==========================================

    @classmethod
    def _validate_path(cls, value: str) -> str:

        if (
            not isinstance(value, str)
            or not value
            or len(value) > 1024
            or "\\" in value
        ):
            raise WorkspaceSecurityError(
                "Invalid workspace path."
            )

        parts = value.split("/")

        for part in parts:

            if (
                not part
                or part in {".", ".."}
                or part.endswith((" ", "."))
                or any(
                    char in ':<>"|?*'
                    or ord(char) < 32
                    or ord(char) == 127
                    for char in part
                )
            ):
                raise WorkspaceSecurityError(
                    "Unsafe workspace path."
                )

            if (
                part.split(".", 1)[0].upper()
                in cls.RESERVED_NAMES
            ):
                raise WorkspaceSecurityError(
                    "Reserved filesystem name."
                )

            if part.casefold() == ".git":
                raise WorkspaceSecurityError(
                    "Git metadata is not allowed."
                )

        return value

    @classmethod
    def _safe_destination(
        cls,
        root: Path,
        file_path: str,
    ) -> Path:

        path = cls._validate_path(file_path)

        destination = root.joinpath(*path.split("/"))

        for parent in (
            destination,
            *destination.parents,
        ):
            if parent == root:
                break

            if parent.is_symlink():
                raise WorkspaceSecurityError(
                    "Symbolic links are not allowed."
                )

        if not destination.resolve().is_relative_to(
            root.resolve()
        ):
            raise WorkspaceSecurityError(
                "Path escapes workspace."
            )

        return destination

    # ==========================================
    # Verify repository identity
    # ==========================================

    async def _verify_repository(
        self,
        client: GitHubClient,
        context: ExecutionContext,
        repository_path: str,
    ):

        repository = await client.get(
            repository_path
        )

        if (
            not isinstance(repository, dict)
            or repository.get("id")
            != context.github_repo_id
        ):
            raise WorkspaceSnapshotError(
                "GitHub repository identity mismatch."
            )

    # ==========================================
    # Retrieve complete commit tree
    # ==========================================

    async def _get_entries(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        commit_sha: str,
    ) -> list[dict]:

        self._validate_sha(commit_sha)

        root_tree_sha = (
            await self.file_context._get_root_tree(
                client,
                repository_path=repository_path,
                commit_sha=commit_sha,
            )
        )

        self._validate_sha(root_tree_sha)

        response = await client.get(
            f"{repository_path}/git/trees/"
            f"{root_tree_sha}",
            params={"recursive": 1},
        )

        if (
            not isinstance(response, dict)
            or response.get("sha") != root_tree_sha
            or response.get("truncated") is not False
            or not isinstance(response.get("tree"), list)
        ):
            raise WorkspaceSnapshotError(
                "Complete repository tree is required."
            )

        return response["tree"]

    # ==========================================
    # Validate tree before writing files
    # ==========================================

    def _validate_entries(
        self,
        entries: list[dict],
    ) -> tuple[list[dict], int]:

        files = []
        paths = {}
        total_bytes = 0

        for entry in entries:

            if not isinstance(entry, dict):
                raise WorkspaceSnapshotError(
                    "Invalid repository tree entry."
                )

            path = self._validate_path(
                entry.get("path")
            )

            normalized = path.casefold()

            if normalized in paths:
                raise WorkspaceSecurityError(
                    "Duplicate or case-conflicting path."
                )

            entry_type = entry.get("type")
            mode = entry.get("mode")

            paths[normalized] = (
                path,
                entry_type,
            )

            self._validate_sha(entry.get("sha"))

            if (
                entry_type == "tree"
                and mode == "040000"
            ):
                continue

            if (
                entry_type != "blob"
                or mode not in self.REGULAR_FILE_MODES
            ):
                raise WorkspaceSecurityError(
                    "Symlinks and submodules are not supported."
                )

            size = entry.get("size")

            if type(size) is not int or size < 0:
                raise WorkspaceSnapshotError(
                    "Invalid repository file size."
                )

            if (
                size
                > self.settings.AGENT_WORKSPACE_MAX_FILE_BYTES
            ):
                raise WorkspaceLimitError(
                    "Repository file exceeds size limit."
                )

            total_bytes += size
            files.append(entry)

            if (
                len(files)
                > self.settings.AGENT_WORKSPACE_MAX_FILES
            ):
                raise WorkspaceLimitError(
                    "Workspace file limit exceeded."
                )

            if (
                total_bytes
                > self.settings.AGENT_WORKSPACE_MAX_TOTAL_BYTES
            ):
                raise WorkspaceLimitError(
                    "Workspace total size limit exceeded."
                )

        # Verify that all parent paths are real
        # directories with consistent casing.

        for path, _ in paths.values():

            parts = path.split("/")

            for index in range(1, len(parts)):

                parent = "/".join(parts[:index])

                if paths.get(parent.casefold()) != (
                    parent,
                    "tree",
                ):
                    raise WorkspaceSecurityError(
                        "Conflicting parent directory."
                    )

        return files, total_bytes

    # ==========================================
    # Retrieve and verify Git blob
    # ==========================================

    async def _fetch_blob(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        entry: dict,
    ) -> bytes:

        sha = self._validate_sha(entry["sha"])
        size = entry["size"]

        response = await client.get(
            f"{repository_path}/git/blobs/{sha}"
        )

        if (
            not isinstance(response, dict)
            or response.get("sha") != sha
            or response.get("encoding") != "base64"
            or not isinstance(response.get("content"), str)
        ):
            raise WorkspaceSnapshotError(
                "Invalid GitHub blob response."
            )

        encoded = "".join(
            response["content"].splitlines()
        )

        if len(encoded) > 4 * ((size + 2) // 3):
            raise WorkspaceLimitError(
                "Encoded blob exceeds declared size."
            )

        try:
            raw = base64.b64decode(
                encoded,
                validate=True,
            )

        except (binascii.Error, ValueError) as exc:
            raise WorkspaceSnapshotError(
                "Invalid blob encoding."
            ) from exc

        if len(raw) != size:
            raise WorkspaceSnapshotError(
                "Git blob size mismatch."
            )

        git_blob = (
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        )

        if hashlib.sha1(git_blob).hexdigest() != sha:
            raise WorkspaceSnapshotError(
                "Git blob integrity mismatch."
            )

        return raw

    # ==========================================
    # Workspace lifecycle
    # ==========================================

    @asynccontextmanager
    async def create(
        self,
        client: GitHubClient,
        *,
        context: ExecutionContext,
    ) -> AsyncIterator[ExecutionWorkspace]:

        repository_path = (
            self.file_context._repository_path(
                context.owner,
                context.repository_name,
            )
        )

        await self._verify_repository(
            client,
            context,
            repository_path,
        )

        entries = await self._get_entries(
            client,
            repository_path=repository_path,
            commit_sha=context.base_commit_sha,
        )

        files, total_bytes = self._validate_entries(
            entries
        )

        execution_id = uuid4()

        with tempfile.TemporaryDirectory(
            prefix=f"agent-{execution_id.hex}-",
        ) as directory:

            root = Path(directory).resolve()

            for entry in files:

                destination = self._safe_destination(
                    root,
                    entry["path"],
                )

                raw = await self._fetch_blob(
                    client,
                    repository_path=repository_path,
                    entry=entry,
                )

                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                with destination.open("xb") as file:
                    file.write(raw)

            yield ExecutionWorkspace(
                root=root,
                info=WorkspaceInfo(
                    execution_id=execution_id,
                    repository_id=context.repository_id,
                    base_commit_sha=context.base_commit_sha,
                    files_count=len(files),
                    total_bytes=total_bytes,
                ),
            )

        # TemporaryDirectory cleans up the workspace
        # when execution exits or raises an exception.


def get_workspace_service() -> WorkspaceService:

    return WorkspaceService()

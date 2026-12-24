
import hashlib

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from app.schemas.agent_execution import ExecutionContext

from app.schemas.agent_codegen import (
    validate_code_content,
)

from app.services.agent.patch_validator import (
    PatchValidator,
)

from app.services.agent.workspace_service import (
    ExecutionWorkspace,
    WorkspaceService,
)


# ==========================================
# Exceptions
# ==========================================

class PatchApplicationError(Exception):
    """Base patch application exception."""


class PatchApplicationConflictError(PatchApplicationError):
    """Workspace content does not match the patch."""


class PatchApplicationSecurityError(PatchApplicationError):
    """Unsafe patch application operation."""


# ==========================================
# Result
# ==========================================

@dataclass(frozen=True)
class PatchApplicationResult:

    execution_id: UUID

    applied_files: tuple[str, ...]

    created_count: int

    modified_count: int


@dataclass(frozen=True)
class PreparedWorkspaceChange:

    destination: Path

    file_path: str

    operation: str

    content: bytes


# ==========================================
# Patch application service
# ==========================================

class PatchApplicationService:

    @staticmethod
    def _verify_original(
        destination: Path,
        patch,
    ) -> None:

        if not destination.is_file():

            raise PatchApplicationConflictError(
                f"Original file is missing: "
                f"{patch.file_path}"
            )

        if destination.is_symlink():

            raise PatchApplicationSecurityError(
                "Symbolic links are not allowed."
            )

        if patch.original_content is None:

            raise PatchApplicationConflictError(
                "Original patch content is missing."
            )

        expected = patch.original_content.encode(
            "utf-8"
        )

        if destination.stat().st_size != len(expected):

            raise PatchApplicationConflictError(
                f"Original file size mismatch: "
                f"{patch.file_path}"
            )

        raw = destination.read_bytes()

        if raw != expected:

            raise PatchApplicationConflictError(
                f"Original file content mismatch: "
                f"{patch.file_path}"
            )

        content_hash = hashlib.sha256(
            raw
        ).hexdigest()

        if content_hash != patch.original_content_hash:

            raise PatchApplicationConflictError(
                f"Original content hash mismatch: "
                f"{patch.file_path}"
            )

        git_blob = (
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        )

        blob_sha = hashlib.sha1(
            git_blob
        ).hexdigest()

        if blob_sha != patch.original_blob_sha:

            raise PatchApplicationConflictError(
                f"Original Git blob mismatch: "
                f"{patch.file_path}"
            )

    # ==========================================
    # Validate and prepare all changes
    # ==========================================

    def _prepare_changes(
        self,
        *,
        workspace: ExecutionWorkspace,
        context: ExecutionContext,
    ) -> list[PreparedWorkspaceChange]:

        if (
            workspace.info.repository_id
            != context.repository_id
            or workspace.info.base_commit_sha
            != context.base_commit_sha
        ):

            raise PatchApplicationConflictError(
                "Workspace repository or revision mismatch."
            )

        if not workspace.root.is_dir():

            raise PatchApplicationError(
                "Workspace is unavailable."
            )

        changes = []
        seen_paths = set()

        for patch in context.patches:

            if patch.task_id != context.task_id:

                raise PatchApplicationSecurityError(
                    "Patch task scope mismatch."
                )

            if (
                patch.base_commit_sha
                != context.base_commit_sha
            ):

                raise PatchApplicationConflictError(
                    "Patch base revision mismatch."
                )

            if patch.status not in {
                "proposed",
                "accepted",
            }:

                raise PatchApplicationError(
                    "Patch is unavailable for testing."
                )

            path = PatchValidator._validate_path(
                patch.file_path
            )

            normalized = path.casefold()

            if normalized in seen_paths:

                raise PatchApplicationSecurityError(
                    "Duplicate patch target."
                )

            seen_paths.add(normalized)

            destination = (
                WorkspaceService._safe_destination(
                    workspace.root,
                    path,
                )
            )

            # Prevent case-conflicting paths and
            # file/directory conflicts.

            current = workspace.root

            parts = path.split("/")

            for index, part in enumerate(parts):

                if current.is_dir():

                    for existing in current.iterdir():

                        if (
                            existing.name.casefold()
                            == part.casefold()
                            and existing.name != part
                        ):

                            raise PatchApplicationConflictError(
                                "Case-conflicting workspace path."
                            )

                current = current / part

                if (
                    index < len(parts) - 1
                    and current.exists()
                    and not current.is_dir()
                ):

                    raise PatchApplicationConflictError(
                        "Target parent is not a directory."
                    )

            validate_code_content(
                patch.proposed_content
            )

            if patch.operation == "create":

                if destination.exists():

                    raise PatchApplicationConflictError(
                        f"New file already exists: {path}"
                    )

                if any(
                    value is not None
                    for value in (
                        patch.original_content,
                        patch.original_content_hash,
                        patch.original_blob_sha,
                    )
                ):

                    raise PatchApplicationConflictError(
                        "New file has original content metadata."
                    )

            elif patch.operation == "modify":

                self._verify_original(
                    destination,
                    patch,
                )

            else:

                raise PatchApplicationSecurityError(
                    "Unsupported patch operation."
                )

            changes.append(
                PreparedWorkspaceChange(
                    destination=destination,
                    file_path=path,
                    operation=patch.operation,
                    content=patch.proposed_content.encode(
                        "utf-8"
                    ),
                )
            )

        if not changes:

            raise PatchApplicationError(
                "No patches to apply."
            )

        for path in seen_paths:

            if any(
                other.startswith(path + "/")
                for other in seen_paths
                if other != path
            ):

                raise PatchApplicationSecurityError(
                    "Conflicting patch target paths."
                )

        return changes

    # ==========================================
    # Apply validated changes
    # ==========================================

    def apply(
        self,
        *,
        workspace: ExecutionWorkspace,
        context: ExecutionContext,
    ) -> PatchApplicationResult:

        changes = self._prepare_changes(
            workspace=workspace,
            context=context,
        )

        created_count = 0
        modified_count = 0

        try:

            for change in changes:

                destination = (
                    WorkspaceService._safe_destination(
                        workspace.root,
                        change.file_path,
                    )
                )

                destination.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                if change.operation == "create":

                    with destination.open("xb") as file:

                        file.write(change.content)

                    created_count += 1

                else:

                    destination.write_bytes(
                        change.content
                    )

                    modified_count += 1

        except OSError as exc:

            # Caller must discard the entire workspace
            # if any filesystem write fails.

            raise PatchApplicationError(
                "Unable to apply workspace changes."
            ) from exc

        return PatchApplicationResult(
            execution_id=workspace.info.execution_id,
            applied_files=tuple(
                change.file_path
                for change in changes
            ),
            created_count=created_count,
            modified_count=modified_count,
        )


def get_patch_application_service():

    return PatchApplicationService()

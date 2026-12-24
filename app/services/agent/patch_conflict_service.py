import ast
import json
import tomllib

from pathlib import PurePosixPath
from urllib.parse import quote

from app.schemas.agent_patch import (
    GeneratedPatchSet,
    ValidatedPatchSet,
    FileValidationResult,
)

from app.services.agent.patch_validator import (
    PatchValidator,
)

from app.services.agent.file_context_service import (
    FileContextService,
)

from app.services.github.client import GitHubClient

# ==========================================
# Exceptions
# ==========================================

class PatchConflictError(Exception):
    """Base patch conflict exception."""

class PatchRevisionConflictError(PatchConflictError):
    """Repository revision has changed."""

class PatchFileConflictError(PatchConflictError):
    """Original file no longer matches."""

class PatchSyntaxError(PatchConflictError):
    """Generated source contains invalid syntax."""

class PatchRepositoryError(PatchConflictError):
    """Repository identity or branch is invalid."""

# ==========================================
# Patch conflict service
# ==========================================

class PatchConflictService:

    def __init__(
        self,
        patch_validator: PatchValidator | None = None,
        file_context_service: FileContextService | None = None,
    ):

        self.patch_validator = (
            patch_validator or PatchValidator()
        )

        self.file_context_service = (
            file_context_service or FileContextService()
        )

    # ==========================================
    # Repository identity and branch
    # ==========================================

    async def _get_default_branch(
        self,
        client: GitHubClient,
        *,
        repository_path: str,
        github_repo_id: int,
    ) -> str:

        repository = await client.get(
            repository_path
        )

        if (
            not isinstance(repository, dict)
            or repository.get("id") != github_repo_id
        ):
            raise PatchRepositoryError(
                "GitHub repository identity mismatch."
            )

        branch = repository.get(
            "default_branch"
        )

        if (
            not isinstance(branch, str)
            or not branch.strip()
            or any(
                ord(char) < 32
                for char in branch
            )
        ):
            raise PatchRepositoryError(
                "Repository default branch is unavailable."
            )

        return branch

    # ==========================================
    # Retrieve current branch revision
    # ==========================================

    @staticmethod
    async def _get_head_commit(
        client: GitHubClient,
        *,
        repository_path: str,
        branch: str,
    ) -> str:

        response = await client.get(
            f"{repository_path}/branches/"
            f"{quote(branch, safe='')}"
        )

        if not isinstance(response, dict):

            raise PatchRepositoryError(
                "Invalid GitHub branch response."
            )

        commit = response.get("commit")

        if not isinstance(commit, dict):

            raise PatchRepositoryError(
                "Missing branch commit."
            )

        sha = commit.get("sha")

        if (
            not isinstance(sha, str)
            or len(sha) != 40
            or any(
                char not in "0123456789abcdef"
                for char in sha
            )
        ):
            raise PatchRepositoryError(
                "Invalid branch commit SHA."
            )

        return sha

    # ==========================================
    # Syntax validation
    # ==========================================

    @staticmethod
    def validate_syntax(
        file_path: str,
        content: str,
    ) -> str:

        extension = PurePosixPath(
            file_path
        ).suffix.lower()

        try:

            if extension in {".py", ".pyi"}:

                ast.parse(
                    content,
                    filename=file_path,
                )

                return "passed"

            if extension == ".json":

                def reject_constant(value):

                    raise ValueError(
                        "Invalid JSON constant."
                    )

                json.loads(
                    content,
                    parse_constant=reject_constant,
                )

                return "passed"

            if extension == ".toml":

                tomllib.loads(content)

                return "passed"

        except (
            SyntaxError,
            ValueError,
            RecursionError,
        ) as exc:

            line = getattr(
                exc,
                "lineno",
                None,
            )

            message = (
                f"Invalid syntax in {file_path}"
            )

            if line is not None:

                message += f" at line {line}"

            # Avoid exposing source content
            # through exception messages.

            raise PatchSyntaxError(
                message
            ) from None

        return "not_checked"

    # ==========================================
    # Main conflict validation
    # ==========================================

    async def validate(
        self,
        client: GitHubClient,
        *,
        patch_set: GeneratedPatchSet,
        allowed_paths: list[str],
        owner: str,
        repo: str,
        github_repo_id: int,
    ) -> ValidatedPatchSet:

        # 1. Validate patch structure first.

        self.patch_validator.validate(
            patch_set,
            allowed_paths=allowed_paths,
        )

        # 2. Verify repository identity.

        repository_path = (
            self.file_context_service._repository_path(
                owner,
                repo,
            )
        )

        branch = await self._get_default_branch(
            client,
            repository_path=repository_path,
            github_repo_id=github_repo_id,
        )

        # 3. Check current branch HEAD.

        head_sha = await self._get_head_commit(
            client,
            repository_path=repository_path,
            branch=branch,
        )

        if (
            head_sha
            != patch_set.indexed_commit_sha
        ):
            raise PatchRevisionConflictError(
                "Repository branch has changed. "
                "Re-index and regenerate the plan."
            )

        # 4. Retrieve current file snapshots.

        target_files = [
            patch.file_path
            for patch in patch_set.patches
        ]

        snapshots = (
            await self.file_context_service.retrieve(
                client,
                owner=owner,
                repo=repo,
                commit_sha=head_sha,
                target_files=target_files,
            )
        )

        if tuple(
            snapshot.file_path
            for snapshot in snapshots
        ) != tuple(target_files):

            raise PatchFileConflictError(
                "Source snapshot list mismatch."
            )

        snapshot_map = {
            snapshot.file_path: snapshot
            for snapshot in snapshots
        }

        results = []

        # 5. Verify every file.

        for patch in patch_set.patches:

            snapshot = snapshot_map[
                patch.file_path
            ]

            if snapshot.commit_sha != head_sha:

                raise PatchRevisionConflictError(
                    "Source snapshot revision mismatch."
                )

            if patch.operation == "create":

                if snapshot.exists:

                    raise PatchFileConflictError(
                        f"New file already exists: "
                        f"{patch.file_path}"
                    )

            else:

                if not snapshot.exists:

                    raise PatchFileConflictError(
                        f"Original file no longer exists: "
                        f"{patch.file_path}"
                    )

                if (
                    snapshot.content_hash
                    != patch.original_content_hash

                    or snapshot.blob_sha
                    != patch.original_blob_sha

                    or snapshot.content
                    != patch.original_content
                ):
                    raise PatchFileConflictError(
                        f"Original file changed: "
                        f"{patch.file_path}"
                    )

            # 6. Validate proposed source syntax.

            syntax_status = self.validate_syntax(
                patch.file_path,
                patch.proposed_content,
            )

            results.append(
                FileValidationResult(
                    file_path=patch.file_path,
                    conflict_free=True,
                    syntax_status=syntax_status,
                )
            )

        # 7. Check branch and revision again.

        current_branch = (
            await self._get_default_branch(
                client,
                repository_path=repository_path,
                github_repo_id=github_repo_id,
            )
        )

        if current_branch != branch:

            raise PatchRevisionConflictError(
                "Default branch changed during validation."
            )

        current_head = await self._get_head_commit(
            client,
            repository_path=repository_path,
            branch=branch,
        )

        if current_head != head_sha:

            raise PatchRevisionConflictError(
                "Repository changed during validation."
            )

        # 8. Return validated patches.

        return ValidatedPatchSet(
            patch_set=patch_set,
            verified_commit_sha=head_sha,
            validation_results=tuple(results),
        )

def get_patch_conflict_service():

    return PatchConflictService()
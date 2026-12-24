
import asyncio
import hashlib
import hmac
import logging

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.repository import Repository

from app.schemas.agent_approval import (
    ApprovalApplyResponse,
)

from app.schemas.agent_execution import (
    AgentExecutionRequest,
)

from app.services.agent.approval_service import (
    ApprovalService,
    ApprovalNotFoundError,
    InvalidApprovalStateError,
    ApprovalVerificationError,
)

from app.services.agent.execution_service import (
    ExecutionService,
)

from app.services.agent.workspace_service import (
    WorkspaceService,
)

from app.services.agent.patch_application_service import (
    PatchApplicationService,
)

from app.services.agent.patch_fingerprint import (
    calculate_patch_fingerprint,
)

from app.services.github.client import (
    GitHubClient,
    GitHubAPIError,
)


logger = logging.getLogger(__name__)


# ==========================================
# Exceptions
# ==========================================

class GitHubApplicationError(Exception):
    """Base GitHub application exception."""


class GitHubApplicationPermissionError(
    GitHubApplicationError
):
    """Repository write permission is unavailable."""


class GitHubApplicationRevisionError(
    GitHubApplicationError
):
    """Repository revision has changed."""


class GitHubApplicationConflictError(
    GitHubApplicationError
):
    """GitHub application conflict."""


class GitHubApplicationUncertainError(
    GitHubApplicationError
):
    """Remote application outcome is uncertain."""


# ==========================================
# GitHub application service
# ==========================================

class GitHubApplicationService:

    def __init__(
        self,
        approval_service=None,
        execution_service=None,
        workspace_service=None,
        patch_application_service=None,
    ):

        self.approval_service = (
            approval_service or ApprovalService()
        )

        self.execution_service = (
            execution_service or ExecutionService()
        )

        self.workspace_service = (
            workspace_service or WorkspaceService()
        )

        self.patch_application_service = (
            patch_application_service
            or PatchApplicationService()
        )

    # ==========================================
    # Git blob fingerprint
    # ==========================================

    @staticmethod
    def _blob_sha(content: str) -> str:

        raw = content.encode("utf-8")

        payload = (
            f"blob {len(raw)}\0".encode("ascii")
            + raw
        )

        return hashlib.sha1(payload).hexdigest()

    # ==========================================
    # Verify repository identity and permission
    # ==========================================

    async def _verify_repository(
        self,
        *,
        client: GitHubClient,
        context,
    ) -> str:

        repository = await client.get_repository(
            owner=context.owner,
            repository=context.repository_name,
        )

        if repository.get("id") != context.github_repo_id:

            raise GitHubApplicationConflictError(
                "GitHub repository identity mismatch."
            )

        permissions = repository.get("permissions")

        if (
            not isinstance(permissions, dict)
            or permissions.get("push") is not True
        ):

            raise GitHubApplicationPermissionError(
                "Repository write permission is required."
            )

        if (
            repository.get("archived")
            or repository.get("disabled")
        ):

            raise GitHubApplicationPermissionError(
                "Repository is unavailable for writes."
            )

        default_branch = repository.get("default_branch")

        if (
            not isinstance(default_branch, str)
            or not default_branch
        ):

            raise GitHubApplicationConflictError(
                "Repository default branch is unavailable."
            )

        return default_branch

    # ==========================================
    # Verify current default branch revision
    # ==========================================

    async def _verify_revision(
        self,
        *,
        client: GitHubClient,
        context,
        default_branch: str,
    ):

        current_sha = await client.get_branch_head(
            owner=context.owner,
            repository=context.repository_name,
            branch_name=default_branch,
        )

        if current_sha != context.base_commit_sha:

            raise GitHubApplicationRevisionError(
                "Repository changed after patch generation. "
                "Generate and test patches again."
            )

    # ==========================================
    # Verify approved execution context
    # ==========================================

    def _prepare_context(
        self,
        db: Session,
        *,
        user_id: int,
        approval,
    ):

        patch_ids = [
            UUID(value)
            for value in approval.patch_ids
        ]

        self.approval_service._lock_patches(
            db,
            task_id=approval.task_id,
            patch_ids=patch_ids,
        )

        preview = (
            self.approval_service.patch_review_service
            .build_preview(
                db,
                user_id=user_id,
                task_id=approval.task_id,
                execution_id=approval.execution_id,
                expected_patch_status="accepted",
            )
        )

        if not preview.can_approve:

            raise ApprovalVerificationError(
                "; ".join(preview.blocking_reasons)
                or "Approved patches are invalid."
            )

        if (
            preview.requires_no_tests_acknowledgement
            and not approval.acknowledge_no_tests
        ):

            raise ApprovalVerificationError(
                "Missing no-tests acknowledgement."
            )

        if set(patch_ids) != {
            patch.id for patch in preview.patches
        }:

            raise ApprovalVerificationError(
                "Approved patch set has changed."
            )

        if not hmac.compare_digest(
            approval.patch_hash,
            preview.patch_hash,
        ):

            raise ApprovalVerificationError(
                "Approved patch fingerprint changed."
            )

        context = self.execution_service.prepare(
            db,
            user_id=user_id,
            task_id=approval.task_id,
            request=AgentExecutionRequest(
                patch_ids=patch_ids,
            ),
        )

        if (
            context.repository_id
            != approval.repository_id
            or context.base_commit_sha
            != approval.base_commit_sha
        ):

            raise ApprovalVerificationError(
                "Approved repository or revision changed."
            )

        if not hmac.compare_digest(
            approval.patch_hash,
            calculate_patch_fingerprint(
                context.patches
            ),
        ):

            raise ApprovalVerificationError(
                "Execution context fingerprint mismatch."
            )

        if any(
            patch.status != "accepted"
            for patch in context.patches
        ):

            raise InvalidApprovalStateError(
                "All patches must be accepted."
            )

        return context

    # ==========================================
    # Build verified Git tree entries
    # ==========================================

    async def _create_tree_entries(
        self,
        *,
        client: GitHubClient,
        context,
    ):

        repository_path = (
            self.workspace_service.file_context
            ._repository_path(
                context.owner,
                context.repository_name,
            )
        )

        original_entries = (
            await self.workspace_service._get_entries(
                client,
                repository_path=repository_path,
                commit_sha=context.base_commit_sha,
            )
        )

        files, _ = (
            self.workspace_service._validate_entries(
                original_entries
            )
        )

        original_files = {
            entry["path"]: entry
            for entry in files
        }

        prepared_entries = []

        # Validate every target before creating blobs.

        for patch in context.patches:

            original = original_files.get(
                patch.file_path
            )

            if patch.operation == "modify":

                if (
                    original is None
                    or original["sha"]
                    != patch.original_blob_sha
                ):

                    raise GitHubApplicationConflictError(
                        "Original Git blob has changed."
                    )

                mode = original["mode"]

            elif patch.operation == "create":

                if original is not None:

                    raise GitHubApplicationConflictError(
                        "Target file already exists."
                    )

                mode = "100644"

            else:

                raise GitHubApplicationConflictError(
                    "Unsupported patch operation."
                )

            prepared_entries.append(
                (patch, mode)
            )

        entries = []

        for patch, mode in prepared_entries:

            blob_sha = await client.create_git_blob(
                owner=context.owner,
                repository=context.repository_name,
                content=patch.proposed_content,
            )

            expected_sha = self._blob_sha(
                patch.proposed_content
            )

            if blob_sha != expected_sha:

                raise GitHubApplicationConflictError(
                    "Created Git blob integrity mismatch."
                )

            entries.append(
                {
                    "path": patch.file_path,
                    "mode": mode,
                    "type": "blob",
                    "sha": blob_sha,
                }
            )

        return entries

    # ==========================================
    # Read existing branch, if available
    # ==========================================

    @staticmethod
    async def _get_existing_branch(
        *,
        client: GitHubClient,
        owner: str,
        repository: str,
        branch_name: str,
    ):

        try:

            return await client.get_branch_head(
                owner=owner,
                repository=repository,
                branch_name=branch_name,
            )

        except GitHubAPIError as exc:

            if exc.status_code == 404:

                return None

            raise

    # ==========================================
    # Finalize successful application
    # ==========================================

    def _complete_application(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        commit_sha: str,
    ) -> ApprovalApplyResponse:

        approval = (
            self.approval_service._lock_approval(
                db,
                user_id=user_id,
                approval_id=approval_id,
            )
        )

        if approval.status == "applied":

            if approval.commit_sha != commit_sha:

                raise GitHubApplicationConflictError(
                    "Stored commit SHA mismatch."
                )

            return self._build_response(approval)

        if (
            approval.status != "applying"
            or approval.commit_sha != commit_sha
        ):

            raise InvalidApprovalStateError(
                "Invalid application completion state."
            )

        patches = self.approval_service._lock_patches(
            db,
            task_id=approval.task_id,
            patch_ids=[
                UUID(value)
                for value in approval.patch_ids
            ],
        )

        if any(
            patch.status != "accepted"
            for patch in patches
        ):

            raise InvalidApprovalStateError(
                "Patch state changed during application."
            )

        # Revalidate the stored snapshot before finalizing.

        self._prepare_context(
            db,
            user_id=user_id,
            approval=approval,
        )

        for patch in patches:

            patch.status = "applied"

        approval.status = "applied"
        approval.error_message = None

        approval.applied_at = datetime.now(
            timezone.utc
        )

        db.flush()

        result = self._build_response(approval)

        db.commit()

        return result

    @staticmethod
    def _build_response(
        approval,
    ) -> ApprovalApplyResponse:

        return ApprovalApplyResponse(
            approval_id=approval.id,
            task_id=approval.task_id,
            repository_id=approval.repository_id,
            status="applied",
            branch_name=approval.branch_name,
            commit_sha=approval.commit_sha,
            applied_at=approval.applied_at,
        )

    # ==========================================
    # Persist failed or uncertain application
    # ==========================================

    def _record_failure(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        error: Exception,
        uncertain: bool,
    ):

        db.rollback()

        approval = (
            self.approval_service._lock_approval(
                db,
                user_id=user_id,
                approval_id=approval_id,
            )
        )

        if approval.status != "applying":

            db.rollback()
            return

        if uncertain:

            # Preserve the commit SHA and applying state
            # for reconciliation.

            approval.error_message = (
                "GitHub application outcome is uncertain. "
                "Reconciliation is required."
            )

        elif isinstance(
            error,
            GitHubApplicationRevisionError,
        ):

            approval.status = "stale"
            approval.error_message = (
                "Repository base revision changed."
            )

        else:

            approval.status = "failed"
            approval.error_message = (
                "Unable to apply approved patches."
            )

        db.commit()

    # ==========================================
    # Apply approved patches
    # ==========================================

    async def apply(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        github_client: GitHubClient,
    ) -> ApprovalApplyResponse:

        approval = (
            self.approval_service._lock_approval(
                db,
                user_id=user_id,
                approval_id=approval_id,
            )
        )

        # Idempotent response for completed applications.

        if approval.status == "applied":

            result = self._build_response(approval)

            db.commit()

            return result

        if approval.status != "approved":

            raise InvalidApprovalStateError(
                "Only approved patches can be applied."
            )

        context = self._prepare_context(
            db,
            user_id=user_id,
            approval=approval,
        )

        branch_name = (
            f"ai-agent/{approval.id.hex}"
        )

        approval.branch_name = branch_name
        approval.status = "applying"
        approval.error_message = None

        # Commit before starting external operations.
        # Concurrent requests now see applying.

        db.commit()

        publication_attempted = False

        try:

            default_branch = (
                await self._verify_repository(
                    client=github_client,
                    context=context,
                )
            )

            if branch_name == default_branch:

                raise GitHubApplicationConflictError(
                    "Default branch modification is forbidden."
                )

            await self._verify_revision(
                client=github_client,
                context=context,
                default_branch=default_branch,
            )

            existing_sha = (
                await self._get_existing_branch(
                    client=github_client,
                    owner=context.owner,
                    repository=context.repository_name,
                    branch_name=branch_name,
                )
            )

            if existing_sha is not None:

                raise GitHubApplicationConflictError(
                    "Agent branch already exists."
                )

            # Validate exact repository contents.

            async with self.workspace_service.create(
                github_client,
                context=context,
            ) as workspace:

                self.patch_application_service.apply(
                    workspace=workspace,
                    context=context,
                )

            # Retrieve original commit tree.

            base_commit = (
                await github_client.get_git_commit(
                    owner=context.owner,
                    repository=context.repository_name,
                    commit_sha=context.base_commit_sha,
                )
            )

            if (
                base_commit.get("sha")
                != context.base_commit_sha
            ):

                raise GitHubApplicationConflictError(
                    "Base commit identity mismatch."
                )

            base_tree_sha = (
                github_client._extract_git_sha(
                    base_commit.get("tree")
                )
            )

            entries = await self._create_tree_entries(
                client=github_client,
                context=context,
            )

            tree_sha = (
                await github_client.create_git_tree(
                    owner=context.owner,
                    repository=context.repository_name,
                    base_tree_sha=base_tree_sha,
                    entries=entries,
                )
            )

            commit_sha = (
                await github_client.create_git_commit(
                    owner=context.owner,
                    repository=context.repository_name,
                    message=(
                        "Apply approved AI agent patches\n\n"
                        f"Approval: {approval_id}"
                    ),
                    tree_sha=tree_sha,
                    parent_sha=context.base_commit_sha,
                )
            )

            # Recheck repository and revision before
            # publishing any visible branch.

            current_default_branch = (
                await self._verify_repository(
                    client=github_client,
                    context=context,
                )
            )

            if (
                current_default_branch != default_branch
                or branch_name == current_default_branch
            ):

                raise GitHubApplicationRevisionError(
                    "Repository default branch changed."
                )

            await self._verify_revision(
                client=github_client,
                context=context,
                default_branch=default_branch,
            )

            approval = (
                self.approval_service._lock_approval(
                    db,
                    user_id=user_id,
                    approval_id=approval_id,
                )
            )

            if approval.status != "applying":

                raise InvalidApprovalStateError(
                    "Application state changed."
                )

            self._prepare_context(
                db,
                user_id=user_id,
                approval=approval,
            )

            # Persist commit SHA before branch publication.

            approval.commit_sha = commit_sha

            db.commit()

            publication_attempted = True

            try:

                await github_client.create_agent_branch(
                    owner=context.owner,
                    repository=context.repository_name,
                    branch_name=branch_name,
                    commit_sha=commit_sha,
                )

            except GitHubAPIError:

                # A failed response does not necessarily
                # mean that branch creation failed.

                actual_sha = (
                    await self._get_existing_branch(
                        client=github_client,
                        owner=context.owner,
                        repository=context.repository_name,
                        branch_name=branch_name,
                    )
                )

                if actual_sha != commit_sha:

                    raise GitHubApplicationUncertainError(
                        "Branch publication could not be verified."
                    )

            return self._complete_application(
                db,
                user_id=user_id,
                approval_id=approval_id,
                commit_sha=commit_sha,
            )

        except (Exception, asyncio.CancelledError) as exc:

            logger.warning(
                "GitHub application interrupted: "
                "approval_id=%s error=%s",
                approval_id,
                type(exc).__name__,
            )

            try:

                self._record_failure(
                    db,
                    user_id=user_id,
                    approval_id=approval_id,
                    error=exc,
                    uncertain=publication_attempted,
                )

            except Exception:

                db.rollback()

                logger.error(
                    "Unable to persist application failure: %s",
                    approval_id,
                )

            if isinstance(exc, asyncio.CancelledError):

                raise

            if publication_attempted:

                raise GitHubApplicationUncertainError(
                    "Application outcome requires reconciliation."
                ) from exc

            raise

    # ==========================================
    # Reconcile uncertain publication
    # ==========================================

    async def reconcile(
        self,
        db: Session,
        *,
        user_id: int,
        approval_id: UUID,
        github_client: GitHubClient,
    ) -> ApprovalApplyResponse:

        approval = (
            self.approval_service._lock_approval(
                db,
                user_id=user_id,
                approval_id=approval_id,
            )
        )

        if approval.status == "applied":

            result = self._build_response(approval)

            db.commit()

            return result

        if (
            approval.status != "applying"
            or not approval.commit_sha
            or not approval.branch_name
        ):

            raise InvalidApprovalStateError(
                "Application cannot be reconciled."
            )

        context = self._prepare_context(
            db,
            user_id=user_id,
            approval=approval,
        )

        branch_name = approval.branch_name
        commit_sha = approval.commit_sha

        db.commit()

        # Read-only recovery: never create or update
        # a branch from the reconciliation operation.

        await self._verify_repository(
            client=github_client,
            context=context,
        )

        actual_sha = await self._get_existing_branch(
            client=github_client,
            owner=context.owner,
            repository=context.repository_name,
            branch_name=branch_name,
        )

        if actual_sha != commit_sha:

            raise GitHubApplicationUncertainError(
                "Expected GitHub branch commit "
                "could not be verified."
            )

        return self._complete_application(
            db,
            user_id=user_id,
            approval_id=approval_id,
            commit_sha=commit_sha,
        )


def get_github_application_service():

    return GitHubApplicationService()

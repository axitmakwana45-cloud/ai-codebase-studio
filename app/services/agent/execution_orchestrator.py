
import asyncio
import logging
import time

from uuid import UUID

from sqlalchemy.orm import Session

from app.core.settings import get_settings

from app.schemas.agent_execution import (
    AgentExecutionRequest,
    StoredExecutionResponse,
    TestExecutionResult,
)

from app.services.github.client import GitHubClient

from app.services.agent.execution_service import (
    ExecutionService,
)

from app.services.agent.workspace_service import (
    WorkspaceService,
)

from app.services.agent.patch_application_service import (
    PatchApplicationService,
)

from app.services.agent.test_runner_service import (
    TestRunnerService,
    SandboxCleanupError,
)

from app.services.agent.failure_analysis_service import (
    FailureAnalysisService,
)

from app.services.agent.execution_persistence_service import (
    ExecutionPersistenceService,
)

logger = logging.getLogger(__name__)

# ==========================================
# Execution orchestrator
# ==========================================

class ExecutionOrchestrator:

    def __init__(
        self,
        execution_service=None,
        workspace_service=None,
        patch_application_service=None,
        test_runner_service=None,
        failure_analysis_service=None,
        persistence_service=None,
    ):

        self.settings = get_settings()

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

        self.test_runner_service = (
            test_runner_service or TestRunnerService()
        )

        self.failure_analysis_service = (
            failure_analysis_service
            or FailureAnalysisService()
        )

        self.persistence_service = (
            persistence_service
            or ExecutionPersistenceService()
        )

    # ==========================================
    # Execute complete pipeline
    # ==========================================

    async def execute(
        self,
        db: Session,
        *,
        user_id: int,
        task_id: UUID,
        request: AgentExecutionRequest,
        github_client: GitHubClient,
        test_files: list[str] | None = None,
    ) -> StoredExecutionResponse:

        # 1. Validate ownership, patch and revision.

        context = self.execution_service.prepare(
            db,
            user_id=user_id,
            task_id=task_id,
            request=request,
        )

        # 2. Persist execution before external work.

        execution = (
            self.persistence_service.create_execution(
                db,
                user_id=user_id,
                context=context,
            )
        )

        execution_id = execution.id

        db.commit()

        started = time.monotonic()

        result = None
        analysis = None
        analysis_error = None
        error_message = None

        stage = "workspace_creation"

        try:

            # 3. Create isolated repository snapshot.
            # Bound the complete workspace/test pipeline.

            async with asyncio.timeout(
                self.settings.AGENT_TASK_TIMEOUT_SECONDS
            ):

                async with self.workspace_service.create(
                    github_client,
                    context=context,
                ) as workspace:

                    # 4. Apply validated patches.

                    stage = "patch_application"

                    self.patch_application_service.apply(
                        workspace=workspace,
                        context=context,
                    )

                    # 5. Run Docker tests.

                    stage = "test_execution"

                    result = (
                        await self.test_runner_service.run(
                            workspace=workspace,
                            test_files=test_files,
                        )
                    )

                    stage = "workspace_cleanup"

            # Workspace and container should be removed
            # before requesting AI failure analysis.

        except asyncio.CancelledError:

            db.rollback()

            cancelled_result = TestExecutionResult(
                status="cancelled",
                duration_seconds=round(
                    time.monotonic() - started,
                    3,
                ),
            )

            try:

                self.persistence_service.complete_execution(
                    db,
                    user_id=user_id,
                    execution_id=execution_id,
                    result=cancelled_result,
                    error_message="Execution cancelled.",
                )

                db.commit()

            except Exception:

                db.rollback()

                logger.error(
                    "Unable to persist cancellation."
                )

            raise

        except asyncio.TimeoutError:

            error_message = (
                "Execution pipeline exceeded its time limit."
            )

            result = TestExecutionResult(
                status="timed_out",
                duration_seconds=round(
                    time.monotonic() - started,
                    3,
                ),
            )

        except SandboxCleanupError:

            error_message = (
                "Sandbox cleanup could not be confirmed."
            )

            logger.error(
                "Sandbox cleanup failed for execution %s",
                execution_id,
            )

            result = TestExecutionResult(
                status="error",
                duration_seconds=round(
                    time.monotonic() - started,
                    3,
                ),
            )

        except Exception as exc:

            logger.exception(
                "Execution failed at stage: %s",
                stage,
            )

            error_message = (
                f"Execution failed during {stage}."
            )

            result = TestExecutionResult(
                status="error",
                duration_seconds=round(
                    time.monotonic() - started,
                    3,
                ),
            )

        # 6. Persist the test outcome first.
        # An AI provider failure must not lose test results.

        try:

            result = result.model_copy(
                update={
                    "stdout": (
                        self.failure_analysis_service._redact(
                            result.stdout
                        )
                    ),
                    "stderr": (
                        self.failure_analysis_service._redact(
                            result.stderr
                        )
                    ),
                }
            )

            response = (
                self.persistence_service.complete_execution(
                    db,
                    user_id=user_id,
                    execution_id=execution_id,
                    result=result,
                    error_message=error_message,
                )
            )

            db.commit()

        except Exception:

            db.rollback()
            raise

        # 7. Optional AI analysis.
        # Infrastructure failures before tests are excluded.

        if (
            error_message is None
            and result.status in {
                "failed",
                "timed_out",
                "error",
            }
        ):

            try:

                analysis = (
                    await self.failure_analysis_service.analyze(
                        db,
                        user_id=user_id,
                        context=context,
                        result=result,
                    )
                )

            except asyncio.CancelledError:

                db.rollback()
                raise

            except Exception as exc:

                db.rollback()

                analysis_error = (
                    "AI failure analysis is unavailable."
                )

                logger.warning(
                    "Failure analysis failed: %s",
                    type(exc).__name__,
                )

            # 8. Attach analysis to the completed record.

            try:

                record = (
                    self.persistence_service
                    ._get_owned_execution(
                        db,
                        user_id=user_id,
                        execution_id=execution_id,
                        lock=True,
                    )
                )

                record.failure_analysis = (
                    analysis.model_dump(mode="json")
                    if analysis is not None
                    else None
                )

                record.analysis_error = analysis_error

                db.flush()
                db.refresh(record)

                response = (
                    StoredExecutionResponse.model_validate(
                        record
                    )
                )

                db.commit()

            except Exception:

                db.rollback()

                logger.error(
                    "Unable to persist failure analysis."
                )

                # Test result was already committed.

                response = (
                    self.persistence_service.get_execution(
                        db,
                        user_id=user_id,
                        execution_id=execution_id,
                    )
                )

        return response

def get_execution_orchestrator():

    return ExecutionOrchestrator()
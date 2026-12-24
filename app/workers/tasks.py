import asyncio
from datetime import datetime,timezone
import logging
from typing import Any

import httpx
from sqlalchemy.exc import OperationalError

from app.db.session import session_local
from app.models.github_webhook_delivery import GithubWebhookDelivery
from app.services.github.client import GitHubAPIError
from app.workers.celery_app import celery_app

from app.models.oauth_account import OAuthAccount
from app.models.repository import Repository
from app.models.repository_analysis import RepositoryAnalysis
from app.services.code_intelligence.indexing_service import (
    index_repository,
)
from uuid import UUID

from app.services.agent.agent_runner import (
    get_agent_execution_runner,
)
logger = logging.getLogger(__name__)

MAX_RETRIES = 3


def is_retryable_error(exc: Exception) -> bool:
    """Return True only for errors likely to be temporary."""

    if isinstance(
        exc,
        (OperationalError, httpx.TimeoutException, httpx.NetworkError),
    ):
        return True

    if isinstance(exc, GitHubAPIError):
        if exc.status_code in {429, 500, 502, 503, 504}:
            return True

        if (
            exc.status_code == 403
            and "rate limit" in exc.message.lower()
        ):
            return True

    return False


@celery_app.task(
    bind=True,
    name="app.workers.tasks.process_pull_request",
    max_retries=MAX_RETRIES,
)
def process_pull_request(
    self,
    repository_id: int,
    repository_name: str,
    pull_request_number: int,
    head_sha: str,
    delivery_id: str,
) -> dict[str, Any]:
    db = session_local()

    try:
        delivery = (
            db.query(GithubWebhookDelivery)
            .filter(
                GithubWebhookDelivery.delivery_id == delivery_id
            )
            .first()
        )

        if delivery is None:
            raise ValueError(
                f"Webhook delivery not found: {delivery_id}"
            )

        delivery.status = "processing"
        db.commit()

        logger.info(
            "Processing PR: repository=%s pr=%s sha=%s "
            "delivery=%s attempt=%s",
            repository_name,
            pull_request_number,
            head_sha,
            delivery_id,
            self.request.retries + 1,
        )

        # TODO: Fetch PR data and run the actual analysis pipeline.
        # Temporary placeholder: no GitHub request is made here.

        result = {
            "repository_id": repository_id,
            "repository_name": repository_name,
            "pull_request_number": pull_request_number,
            "head_sha": head_sha,
            "delivery_id": delivery_id,
        }

        delivery.status = "completed"
        db.commit()

        return {"status": "completed", **result}

    except Exception as exc:
        db.rollback()

        retryable = is_retryable_error(exc)
        retries_used = self.request.retries

        if retryable and retries_used < MAX_RETRIES:
            countdown = 2 ** (retries_used + 1)

            try:
                delivery = (
                    db.query(GithubWebhookDelivery)
                    .filter(
                        GithubWebhookDelivery.delivery_id
                        == delivery_id
                    )
                    .first()
                )

                if delivery is not None:
                    delivery.status = "queued"
                    db.commit()

            except Exception:
                db.rollback()
                logger.exception(
                    "Could not reset delivery status before retry: %s",
                    delivery_id,
                )

            logger.warning(
                "Retrying PR task: delivery=%s attempt=%s "
                "delay_seconds=%s error=%s",
                delivery_id,
                retries_used + 1,
                countdown,
                exc,
            )

            raise self.retry(
                exc=exc,
                countdown=countdown,
            )

        try:
            delivery = (
                db.query(GithubWebhookDelivery)
                .filter(
                    GithubWebhookDelivery.delivery_id == delivery_id
                )
                .first()
            )

            if delivery is not None:
                delivery.status = "failed"
                db.commit()

        except Exception:
            db.rollback()
            logger.exception(
                "Could not persist failed status: delivery=%s",
                delivery_id,
            )

        logger.exception(
            "PR task failed permanently: delivery=%s",
            delivery_id,
        )
        raise

    finally:
        db.close()


@celery_app.task(
    bind=True,
    name="app.workers.tasks.run_repository_analysis",
    max_retries=MAX_RETRIES,
)
def run_repository_analysis(
    self,
    analysis_id : int,
) -> dict[str,Any]:
    """Run repository indexing as a background Celery job."""

    db = session_local()

    try:
        analysis = (
            db.query(RepositoryAnalysis)
            .filter(RepositoryAnalysis.id == analysis_id)
            .first()
        )

        if analysis is None:
            raise ValueError(
                f"Repository analysis not found : {analysis_id}"
            )

        if analysis.status == "completed":
            return {
                "analysis_id" : analysis.id,
                "status" : "completed",
                "result" : analysis.result_summary,
            }

        repository = (
            db.query(Repository)
            .filter(
                Repository.id == analysis.repository_id,
            ).first()
        )

        if repository is None:
            raise ValueError(
                f"Repository not found for analysis {analysis_id}"
            )

        oauth_accound = (
            db.query(OAuthAccount)
            .filter(
                OAuthAccount.user_id == repository.user_id,
                OAuthAccount.provider == "github",
            ).first()
        )

        if oauth_accound is None or not oauth_accound.access_token:
            raise ValueError(
                "Github account or access token not found."
            )

        logger.info(
            "starting repository analysis: analysis_id=%s"
            "repository_id=%s attempt=%s",
            analysis_id,
            repository.id,
            self.request.retries + 1,
        )

        result = asyncio.run(
            index_repository(
                db=db,
                repository=repository,
                access_token=oauth_accound.access_token,
                ref=analysis.requested_ref,
                analysis_id=analysis.id,
            )
        )

        return {
            "analysis_id" : analysis_id,
            "status" : "completed",
            "result" : result,
        }

    except Exception as exc:
        db.rollback()

        retryable = is_retryable_error(exc)
        retries_used = self.request.retries

        analysis = (
            db.query(RepositoryAnalysis)
            .filter(RepositoryAnalysis.id == analysis_id)
            .first()
        )

        if retryable and retries_used < MAX_RETRIES:
            if analysis is not None:
                analysis.status = "queued"
                analysis.error_message = None
                db.commit()


            countdown = 2 ** (retries_used + 1)

            logger.warning(
                "Retrying repository analysis: analysis_id=%s "
                "attempt=%s delay=%s error=%s",
                analysis_id,
                retries_used + 1,
                countdown,
                exc,
            )

            raise self.retry(
                exc=exc,
                countdown=countdown,
            )

        if analysis is not None:
            analysis.status = "failed"
            analysis.error_message = str(exc)[:4000]
            analysis.completed_at = datetime.now(timezone.utc)
            db.commit()

        logger.exception(
            "Repository analysis failed: analysis_id=%s",
            analysis_id,
        )
        raise

    finally:
        db.close()

@celery_app.task(
    bind=True,
    name="app.workers.tasks.run_agent_task",
    max_retries=0,
)
def run_agent_task(
    self,
    task_id: str,
    user_id: int,
) -> dict[str, Any]:
    """
    Execute an agent task in a background Celery worker.

    The execution runner owns task state transitions
    and database transaction management.
    """

    db = session_local()

    try:
        parsed_task_id = UUID(task_id)

        logger.info(
            "Starting agent task: task_id=%s user_id=%s",
            task_id,
            user_id,
        )

        runner = get_agent_execution_runner()

        result = asyncio.run(
            runner.run(
                db=db,
                task_id=parsed_task_id,
                user_id=user_id,
            )
        )

        logger.info(
            "Agent task finished: task_id=%s status=%s",
            task_id,
            result["status"],
        )

        return result

    except Exception as exc:
        db.rollback()

        logger.error(
            "Agent worker failed: task_id=%s error_type=%s",
            task_id,
            type(exc).__name__,
        )

        raise

    finally:
        db.close()
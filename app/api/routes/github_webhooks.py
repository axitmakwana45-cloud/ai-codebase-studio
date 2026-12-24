import json
import logging
from typing import Any
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from fastapi import APIRouter,Header,HTTPException,Request,status,Depends
from app.core.settings import get_settings
from app.db.session import get_db
from app.services.github.webhooks import varify_github_signature
from app.models.github_webhook_delivery import GithubWebhookDelivery
from app.workers.tasks import process_pull_request
logger = logging.getLogger(__name__)

router = APIRouter(tags=["Github Webhooks"])

SUPPORTED_PR_ACTIONS = {
    "opened",
    "reopened",
    "synchronize",
    "closed",
}


def reserve_webhook_delivery(
    db: Session,
    delivery_id: str,
    event_type: str,
) -> bool:
    """
    Reserve a GitHub delivery ID in PostgreSQL.

    Returns:
        True: new delivery was stored.
        False: delivery already exists.

    Raises:
        Database errors if reservation cannot be completed.
    """

    delivery = GithubWebhookDelivery(
        delivery_id=delivery_id,
        event_type=event_type,
        status="received",
    )

    db.add(delivery)

    try:
        db.commit()
        return True

    except IntegrityError:
        db.rollback()

        existing_delivery = (
            db.query(GithubWebhookDelivery)
            .filter(
                GithubWebhookDelivery.delivery_id == delivery_id
            )
            .first()
        )

        if existing_delivery is not None:
            return False

        # This was another integrity problem, not a duplicate.
        raise



@router.post("/github/webhooks")
async def receive_github_webhook(
    request : Request,
    db: Session = Depends(get_db),
    x_hub_signature_256 : str | None = Header(default=None),
    x_github_event : str | None = Header(default=None),
    x_github_delivery : str | None = Header(default=None),
) -> dict[str,Any]:
    """Receive and validate Github webhook deliveries. """

    if not x_hub_signature_256:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Misssing x-hub-signature-256 header.",
        )

    if not x_github_event or not x_github_delivery:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing required Github webhook headers",
        )

    body = await request.body()

    settings = get_settings()
    
    if not varify_github_signature(
        payload_body=body,
        signature_header=x_hub_signature_256,
        secret=settings.GITHUB_WEBHOOK_SECRET,
    ):
        logger.warning(
            "Rejected Github webhook with invalid siganature : delivery = %s",
            x_github_delivery,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid webhook signature",
        )

    try:
        payload = json.loads(body)
    except(json.JSONDecodeError,UnicodeDecodeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Json payload",
        )

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must be a json object",
        )

    
    is_new_delivery = reserve_webhook_delivery(
        db=db,
        delivery_id=x_github_delivery,
        event_type=x_github_event,
    )

    if not is_new_delivery:
        logger.info(
            "Duplicate GitHub webhook ignored: delivery=%s event=%s",
            x_github_delivery,
            x_github_event,
        )

        return {
            "status": "duplicate",
            "event": x_github_event,
            "delivery_id": x_github_delivery,
        }


    repository = payload.get("repository") or {}

    if not isinstance(repository,dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid repository payload",
        )
    repository_name = repository.get("full_name")

    repository_id = repository.get("id")

    if x_github_event not in {"pull_request","push"}:
        logger.info(
            "Ignore unsupported githubevent : event=%s delivery=%s",
            x_github_event,
            x_github_delivery
        )

        return {
            "status" : "ignored",
            "event" : x_github_event,
            "delivery_id" : x_github_delivery,
        }

    if not repository_name or repository_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing repository identity",
        )

    if x_github_event == "pull_request":
        action = payload.get("action")
        pull_request = payload.get("pull_request")

        if not isinstance(pull_request, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing or invalid pull_request object",
            )

        if action not in SUPPORTED_PR_ACTIONS:
            logger.info(
                "Ignored pull request action: repository=%s action=%s",
                repository_name,
                action,
            )
            return {
                "status": "ignored",
                "event": x_github_event,
                "action": action,
                "delivery_id": x_github_delivery,
            }

        head = pull_request.get("head") or {}
        head_sha = head.get("sha") if isinstance(head, dict) else None
        
        # Validate the data required by the background task.
        pr_number = pull_request.get("number")

        if (
            not isinstance(repository_id, int)
            or isinstance(repository_id, bool)
            or not isinstance(pr_number, int)
            or isinstance(pr_number, bool)
            or not isinstance(head_sha, str)
            or not head_sha
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid repository ID, PR number, or head SHA",
            )

        # Queue the PR analysis in Celery.
        try:
            task = process_pull_request.delay(
                repository_id=repository_id,
                repository_name=repository_name,
                pull_request_number=pr_number,
                head_sha=head_sha,
                delivery_id=x_github_delivery,
            )
            delivery = (
                db.query(GithubWebhookDelivery)
                .filter(
                    GithubWebhookDelivery.delivery_id == x_github_delivery
                )
                .first()
            )

            if delivery is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Webhook delivery reservation not found",
                )

            delivery.status = "queued"
            db.commit()
        except Exception as exc:
            logger.exception(
                "Failed to queue PR analysis: delivery=%s",
                x_github_delivery,
            )

            # Remove the reservation so GitHub can retry the delivery.
            # This is a basic recovery strategy, not an exactly-once guarantee.
            try:
                db.query(GithubWebhookDelivery).filter(
                    GithubWebhookDelivery.delivery_id == x_github_delivery
                ).delete(synchronize_session=False)
                db.commit()
            except Exception:
                db.rollback()
                logger.exception(
                    "Failed to release webhook reservation: delivery=%s",
                    x_github_delivery,
                )

            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Could not queue PR analysis; retry delivery later",
            ) from exc

        logger.info(
            "Queued PR analysis: task_id=%s delivery=%s",
            task.id,
            x_github_delivery,
        )

        logger.info(
            "Received pull request event: repository=%s "
            "repository_id=%s action=%s pr_number=%s head_sha=%s delivery=%s",
            repository_name,
            repository_id,
            action,
            pull_request.get("number"),
            head_sha,
            x_github_delivery,
        )

        return {
            "status": "accepted",
            "event": "pull_request",
            "action": action,
            "repository": repository_name,
            "pull_request_number": pull_request.get("number"),
            "delivery_id": x_github_delivery,
        }

    # 7. Handle push events.
    if x_github_event == "push":
        commits = payload.get("commits", [])
        head_commit = payload.get("head_commit")

        if not isinstance(commits, list):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid commits payload",
            )

        logger.info(
            "Received push event: repository=%s repository_id=%s "
            "ref=%s commit_count=%s head_commit=%s delivery=%s",
            repository_name,
            repository_id,
            payload.get("ref"),
            len(commits),
            head_commit.get("id") if isinstance(head_commit, dict) else None,
            x_github_delivery,
        )

        return {
            "status": "accepted",
            "event": "push",
            "repository": repository_name,
            "ref": payload.get("ref"),
            "commit_count": len(commits),
            "delivery_id": x_github_delivery,
        }
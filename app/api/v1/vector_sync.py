import logging

from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db

from app.models.repository import Repository
from app.models.user import Usermodel

from app.services.rag.vector_sync import (
    CodeVectorSyncService,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/repositories",
    tags=["Vector Synchronization"],
)

@router.post("/{repository_id}/sync-vectors")
async def sync_repository_vectors(
    repository_id : int,
    batch_size : int = 32,
    db : Session = Depends(get_db),
    current_user : Usermodel = Depends(get_current_user)
):
    """
    Generate embeddings and synchronize repository chunks
    with Qdrant
    """

    if repository_id <= 0:
        raise HTTPException(
            status_code=400,
            detail="Repository id must be positive"
        )

    if batch_size < 1 or batch_size > 128:
        raise HTTPException(
            status_code=400,
            detail="Batch size must be between 1 and 128."
        )

    repository = (
        db.query(Repository)
        .filter(
            Repository.id == repository_id,
            Repository.user_id == current_user.id,
        )
        .first()
    )

    if repository is None:
        raise HTTPException(
            status_code=404,
            detail="Repository not found.",
        )

    service = CodeVectorSyncService(db=db)

    try:
        result = await service.sync_repository(
            repository_id=repository_id,
            batch_size=batch_size,
        )

        return result

    except Exception as exc:
        db.rollback()
        logger.exception(
            "Vector synchronization failed for repository_id=%s",
            repository_id,
        )

        raise HTTPException(
            status_code=502,
            detail=(
                "Vector synchronization could not reach or configure its "
                "embedding/vector services. Check server logs."
            ),
        ) from exc

    finally:
        await service.close()

    
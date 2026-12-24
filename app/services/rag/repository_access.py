
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.models.repository import Repository
from app.models.user import Usermodel


def get_owned_repository(
    db: Session,
    current_user: Usermodel,
    repository_id: int,
) -> Repository:
    """
    Return a repository only if it belongs to the current user.

    Return 404 for both missing and unauthorized repositories
    to avoid revealing whether another user's repository exists.
    """

    if repository_id <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid repository ID.",
        )

    statement = select(Repository).where(
        Repository.id == repository_id,
        Repository.user_id == current_user.id,
    )

    repository = db.scalar(statement)

    if repository is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Repository not found.",
        )

    return repository

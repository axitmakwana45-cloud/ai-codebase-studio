
from fastapi import Request, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.security import decode_session_token
from app.models.user import Usermodel
from app.core.settings import get_settings

settings = get_settings()


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> Usermodel:
    token = request.cookies.get(settings.SESSION_COOKIE_NAME)

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
        )

    user_id = decode_session_token(token)

    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session",
        )

    user = db.query(Usermodel).filter(
        Usermodel.id == user_id
    ).first()

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="User not found",
        )

    return user

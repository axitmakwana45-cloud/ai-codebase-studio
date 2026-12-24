
from urllib.parse import urlencode
import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from httpx import HTTPError
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_db
from app.core.security import generate_oauth_state, create_session_id
from app.core.settings import get_settings
from app.services.github_oauth import (
    exchange_code_for_token,
    get_github_user,
)
from app.models.user import Usermodel
from app.models.oauth_account import OAuthAccount
from app.api.deps import get_current_user

import logging
from sqlalchemy.exc import SQLAlchemyError

logger = logging.getLogger(__name__)

settings = get_settings()
router = APIRouter(prefix="/auth", tags=["auth"])

GITHUB_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"


@router.get("/github/login")
def github_login(response: Response):
    state = generate_oauth_state()

    response.set_cookie(
        key="oauth_state",
        value=state,
        httponly=True,
        secure=False,  # Set True when using HTTPS in production
        samesite="lax",
        max_age=600,
        path="/",
    )

    params = {
        "client_id": settings.GITHUB_CLIENT_ID,
        "redirect_uri": settings.GITHUB_REDIRECT_URI,
        "scope": "read:user user:email repo",
        "state": state,
    }

    return {
        "authorize_url": f"{GITHUB_AUTHORIZE_URL}?{urlencode(params)}"
    }


@router.get("/github/callback")
async def github_callback(
    request: Request,
    response: Response,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    saved_state = request.cookies.get("oauth_state")

    if (
        error
        or not code
        or not state
        or not saved_state
        or not hmac.compare_digest(saved_state, state)
    ):
        raise HTTPException(
            status_code=400,
            detail="GitHub authorization failed or state is invalid",
        )

    try:
        access_token = await exchange_code_for_token(code)
        gh_user = await get_github_user(access_token)

        github_id = gh_user.get("id")
        github_login = gh_user.get("login")

        if github_id is None or not github_login:
            raise HTTPException(
                status_code=502,
                detail="GitHub returned an invalid user profile",
            )

        user = (
            db.query(Usermodel)
            .filter(Usermodel.github_id == github_id)
            .first()
        )

        if user is None:
            user = Usermodel(
                github_id=github_id,
                github_login=github_login,
                email=gh_user.get("email"),
                avatar_url=gh_user.get("avatar_url"),
            )
            db.add(user)
            db.flush()
        else:
            user.github_login = github_login
            user.email = gh_user.get("email") or user.email
            user.avatar_url = gh_user.get("avatar_url")

        account = (
            db.query(OAuthAccount)
            .filter(
                OAuthAccount.user_id == user.id,
                OAuthAccount.provider == "github",
            )
            .first()
        )

        if account is None:
            account = OAuthAccount(
                user_id=user.id,
                provider="github",
                access_token=access_token,
            )
            db.add(account)
        else:
            account.access_token = access_token

        db.commit()
        db.refresh(user)

        session_token = create_session_id(user.id)

    except HTTPException:
        db.rollback()
        raise
    except HTTPError:
        db.rollback()
        raise HTTPException(
            status_code=502,
            detail="Could not communicate with GitHub",
        )
    except (SQLAlchemyError, KeyError, ValueError):
        db.rollback()
        logger.exception("GitHub authentication failed")
        raise HTTPException(
            status_code=500,
            detail="Authentication could not be completed",
        )

    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=session_token,
        httponly=True,
        secure=False,  # Set True when using HTTPS in production
        samesite="lax",
        max_age=settings.SESSION_MAX_AGE,
        path="/",
    )
    response.delete_cookie("oauth_state", path="/")

    return {
        "status": "ok",
        "github_login": user.github_login,
    }


@router.get("/me")
def get_me(
    user: Usermodel = Depends(get_current_user),
):
    return {
        "id": user.id,
        "github_id": user.github_id,
        "github_login": user.github_login,
        "email": user.email,
        "avatar_url": user.avatar_url,
    }


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=False,  # Match the cookie settings used at login
        samesite="lax",
    )
    return {"status": "logged out"}

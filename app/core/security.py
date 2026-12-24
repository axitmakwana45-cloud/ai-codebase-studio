
import secrets
import jwt

from datetime import datetime, timedelta, timezone


from app.core.settings import get_settings

settings = get_settings()


def generate_oauth_state() -> str:
    return secrets.token_urlsafe(32)


def create_session_id(user_id: int) -> str:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(seconds=settings.SESSION_MAX_AGE),
    }

    return jwt.encode(
        payload,
        settings.SESSION_SECRET_KEY,
        algorithm="HS256",
    )


def decode_session_token(token: str) -> int | None:
    try:
        payload = jwt.decode(
            token,
            settings.SESSION_SECRET_KEY,
            algorithms=["HS256"],
        )
        return int(payload["sub"])
    except:
        return None

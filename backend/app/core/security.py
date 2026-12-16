from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import settings

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except (ValueError, TypeError):
        return False


def create_token(user: dict) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({
        "sub": str(user["_id"]), "role": user["role"],
        "token_version": user.get("token_version", 0),
        "iat": now, "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }, settings.jwt_secret, algorithm=ALGORITHM)

from bson import ObjectId
from fastapi import Cookie, Depends, HTTPException, status
import jwt

from app.core.config import settings
from app.core.serialization import document
from app.db.mongo import get_db


async def current_user(access_token: str | None = Cookie(default=None)) -> dict:
    if not access_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign in required")
    try:
        payload = jwt.decode(access_token, settings.jwt_secret, algorithms=["HS256"])
        user_id = ObjectId(payload["sub"])
    except Exception:
        raise HTTPException(status_code=401, detail="Session expired. Sign in again.")
    user = await get_db().users.find_one({"_id": user_id, "deleted_at": {"$exists": False}})
    if not user or user.get("status") != "active" or user.get("token_version", 0) != payload.get("token_version"):
        raise HTTPException(status_code=401, detail="Session is no longer valid")
    return user


def require_role(*roles: str):
    async def dependency(user: dict = Depends(current_user)) -> dict:
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail="This account cannot access that area")
        return user
    return dependency


def public_user(user: dict) -> dict:
    return {
        "id": str(user["_id"]), "name": user.get("name"), "email": user.get("email"),
        "phone": user.get("phone"), "role": user["role"], "status": user["status"],
        "wallet_balance_paise": user.get("wallet_balance_paise", 0),
        # The partner record holds document ids (ObjectId), so it is serialised like every other reply.
        "partner": document(user.get("partner")) if user.get("role") == "partner" else None,
    }

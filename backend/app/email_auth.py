"""Customer email verification and recovery for the local demo."""
import hashlib
import secrets
from datetime import timedelta, timezone

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.deps import public_user
from app.core.responses import EnvelopeRoute
from app.core.secure_fields import protect_text, reveal_text
from app.core.security import hash_password, create_token
from app.db.mongo import get_db
from app.core.demo import demo_allowed, now_utc

email_router = APIRouter(route_class=EnvelopeRoute)
COMMON = {"12345678", "123456789", "1234567890", "password", "password1", "password123",
          "qwerty123", "iloveyou", "11111111", "00000000", "abcd1234", "india123", "welcome1",
          "qwertyuiop", "87654321"}
ACTIVE = {"role": "customer", "status": "active", "deleted_at": {"$exists": False}}


class EmailInput(BaseModel):
    email: EmailStr


class LinkInput(BaseModel):
    token: str


class ResetInput(LinkInput):
    password: str


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def password_hash(password):
    if not isinstance(password, str) or len(password) < 8 or len(password.encode()) > 72:
        raise HTTPException(422, "Use at least 8 characters and at most 72 bytes.")
    if password.lower() in COMMON:
        raise HTTPException(422, "This password is too common. Choose another.")
    return await run_in_threadpool(hash_password, password)


def signed_in(user, response):
    response.set_cookie("access_token", create_token(user), httponly=True,
                        secure=settings.cookie_secure, samesite="lax",
                        max_age=settings.jwt_expire_minutes * 60, path="/")
    return {"user": public_user(user)}


async def issue_link(email, request, response, registration=None):
    db = get_db()
    now = now_utc()
    verify = registration is not None
    action = "verify" if verify else "reset"
    field = "email_verification" if verify else "password_reset"
    lifetime = timedelta(hours=24) if verify else timedelta(minutes=15)
    token, mailbox = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    record = {"token_hash": digest(token), "expires_at": now + lifetime}

    async def write(session):
        if verify:
            # Re-registration replaces only an unfinished registration.
            user = await db.users.find_one({"email": email}, session=session)
            if user and (user["role"] != "customer" or user["status"] != "pending"
                         or not user.get(field) or "deleted_at" in user):
                return
            values = {**registration, field: record, "updated_at": now}
            if user:
                await db.users.update_one({"_id": user["_id"]}, {"$set": values}, session=session)
            else:
                await db.users.insert_one(dict(values, email=email, role="customer", status="pending",
                    created_at=now, token_version=0, wallet_balance_paise=0, addresses=[],
                    recent_searches=[], failed_logins=0), session=session)
        else:
            result = await db.users.update_one({**ACTIVE, "email": email},
                {"$set": {field: record, "updated_at": now}}, session=session)
            if not result.matched_count:
                return
        await db.fake_outbox.insert_one(dict(channel="email", to=email, body=protect_text(token),
            encrypted=True, mailbox_hash=digest(mailbox), action=action,
            created_at=now, updated_at=now, delete_at=now+lifetime), session=session)

    try:
        async with db.client.start_session() as session:
            await session.with_transaction(write)
    except DuplicateKeyError:
        raise HTTPException(409, "Please try again.") from None
    if demo_allowed(request):
        response.set_cookie("demo_email", mailbox, path="/api/v1/demo", httponly=True,
                            secure=settings.cookie_secure, samesite="strict",
                            max_age=int(lifetime.total_seconds()))


async def register_customer(payload, request, response):
    name = payload.name.strip()
    if not name or not name[0].isalpha() or any(not c.isalpha() and c not in " .'-" for c in name):
        raise HTTPException(422, "Enter a valid name.")
    if not payload.accept_terms:
        raise HTTPException(422, "Accept the terms to continue.")
    email = str(payload.email).lower()
    await issue_link(email, request, response, {
        "name": name, "password_hash": await password_hash(payload.password),
        "terms_accepted_at": now_utc(), "marketing_opt_in": payload.marketing_opt_in,
    })
    return {"email": email}


async def email_messages(request):
    mailbox = request.cookies.get("demo_email")
    if not mailbox or not demo_allowed(request):
        return []
    msg = await get_db().fake_outbox.find_one({"channel": "email", "mailbox_hash": digest(mailbox),
                                               "delete_at": {"$gt": now_utc()}})
    if not msg:
        return []
    token = reveal_text(msg["body"])
    verify = msg["action"] == "verify"
    field = "email_verification" if verify else "password_reset"
    if not token or not await get_db().users.find_one({"email": msg["to"], field+".token_hash": digest(token)}):
        return []
    return [{"id": str(msg["_id"]), "to": msg["to"], "channel": "email",
             "at": int(msg["created_at"].replace(tzinfo=timezone.utc).timestamp()*1000),
             "body": "Use this link once within 24 hours." if verify else "Use this link once within 15 minutes.",
             "link": {"action": msg["action"], "token": token,
                      "label": "Verify email" if verify else "Choose a new password"}}]


@email_router.post("/auth/email/verify")
async def verify_email(payload: LinkInput, response: Response):
    now = now_utc()
    user = await get_db().users.find_one_and_update(
        {"role": "customer", "status": "pending", "deleted_at": {"$exists": False},
         "email_verification.token_hash": digest(payload.token), "email_verification.expires_at": {"$gt": now}},
        {"$set": {"status": "active", "email_verified_at": now, "updated_at": now},
         "$unset": {"email_verification": ""}}, return_document=ReturnDocument.AFTER)
    if not user:
        raise HTTPException(400, "Verification link is invalid or expired. Register again.")
    return signed_in(user, response)


@email_router.post("/auth/forgot-password")
@email_router.post("/auth/password/forgot")
async def forgot(payload: EmailInput, request: Request, response: Response):
    await issue_link(str(payload.email).lower(), request, response)
    return {"message": "If the account exists, check the demo inbox."}


@email_router.post("/auth/reset-password")
@email_router.post("/auth/password/reset")
async def reset(payload: ResetInput, response: Response):
    hashed = await password_hash(payload.password)
    now = now_utc()
    user = await get_db().users.find_one_and_update(
        {**ACTIVE, "password_reset.token_hash": digest(payload.token), "password_reset.expires_at": {"$gt": now}},
        {"$set": {"password_hash": hashed, "updated_at": now, "failed_logins": 0, "locked_until": None},
         "$inc": {"token_version": 1}, "$unset": {"password_reset": ""}}, return_document=ReturnDocument.AFTER)
    if not user:
        raise HTTPException(400, "Reset link is invalid or expired.")
    return signed_in(user, response)

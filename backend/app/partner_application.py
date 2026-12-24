"""Limited onboarding access for pending applicants. Never grant delivery permissions here."""
import secrets
from datetime import date, datetime, timedelta, timezone

import jwt
from bson import ObjectId
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, UploadFile
from gridfs import AsyncGridFSBucket
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, field_validator
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.responses import EnvelopeRoute
from app.core.security import ALGORITHM, verify_password
from app.db.mongo import get_db
from app.routers import new_doc, register, utcnow
from app.schemas import RegisterRequest

application = APIRouter(prefix="/partner/application", route_class=EnvelopeRoute, tags=["Partner application"])
AUDIENCE = "partner-application"
LIFETIME = 1800
LIMIT = 5 * 1024 * 1024
APPLICANT = {"role": "partner", "status": {"$in": ["pending", "rejected"]},
             "deleted_at": {"$exists": False}}


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)

    @field_validator("password")
    @classmethod
    def password_size(cls, value):
        if len(value.encode()) > 72:
            raise ValueError("Password must fit in 72 bytes.")
        return value


class Signup(Credentials):
    name: str = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Enter a name.")
        return value.strip()


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(pattern=r"^(?:\+91)?[6-9][0-9]{9}$")
    date_of_birth: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    vehicle_available: StrictBool

    @field_validator("date_of_birth")
    @classmethod
    def check_date(cls, value):
        if date.fromisoformat(value) >= datetime.now(timezone(timedelta(hours=5, minutes=30))).date():
            raise ValueError("Enter a date in the past.")
        return value


def snapshot(user):
    details = user.get("partner", {})
    return {"name": user["name"], "email": user["email"], "phone": user.get("phone"),
            "status": user["status"], "reason": details.get("rejection_reason"),
            "date_of_birth": details.get("date_of_birth"),
            "vehicle_available": details.get("vehicle_available"),
            "documents": len(details.get("documents_file_ids", []))}


def begin(user, response):
    now = utcnow()
    value = jwt.encode({"sub": str(user["_id"]), "aud": AUDIENCE, "iat": now,
                        "exp": now + timedelta(seconds=LIFETIME), "version": user.get("token_version", 0)},
                       settings.jwt_secret, algorithm=ALGORITHM)
    response.set_cookie("application_token", value, max_age=LIFETIME, httponly=True,
                        secure=settings.cookie_secure, samesite="strict", path="/api/v1/partner/application")
    return snapshot(user)


async def applicant(application_token: str | None = Cookie(None)):
    denied = HTTPException(401, "Resume your application to continue.")
    try:
        claims = jwt.decode(application_token or "", settings.jwt_secret, algorithms=[ALGORITHM],
                            audience=AUDIENCE, options={"require": ["sub","exp","version"]})
    except jwt.InvalidTokenError:
        raise denied
    if not ObjectId.is_valid(claims["sub"]):
        raise denied
    user = await get_db().users.find_one({**APPLICANT, "_id": ObjectId(claims["sub"]),
                                          "token_version": claims["version"]})
    if not user:
        raise denied
    return user


@application.post("/start", status_code=201)
async def start(payload: Signup, request: Request, response: Response):
    try:
        created = await register(RegisterRequest(**payload.model_dump(), role="partner"), request, response)
    except DuplicateKeyError:
        raise HTTPException(409, "This email is already registered.")
    user = await get_db().users.find_one({**APPLICANT, "_id": ObjectId(created["user"]["id"])})
    if not user:
        raise HTTPException(409, "Application changed. Sign in again.")
    return begin(user, response)


@application.post("/resume")
async def resume(payload: Credentials, response: Response):
    db = get_db()
    user = await db.users.find_one({**APPLICANT, "email": str(payload.email).lower()})
    invalid = HTTPException(401, "Check your credentials or use partner sign-in if approved.")
    if not user:
        raise invalid
    now = utcnow()
    until = user.get("locked_until")
    if until and until.replace(tzinfo=timezone.utc) > now:
        raise HTTPException(423, "Too many attempts. Try again later.")
    target = {**APPLICANT, "_id": user["_id"], "password_hash": user["password_hash"],
              "$or": [{"locked_until": None}, {"locked_until": {"$lte": now}}]}
    if not await run_in_threadpool(verify_password, payload.password, user["password_hash"]):
        await db.users.update_one(target, [
            {"$set": {"failed_logins": {"$add": [{"$ifNull": ["$failed_logins", 0]}, 1]}, "updated_at": now}},
            {"$set": {"locked_until": {"$cond": [{"$gte": ["$failed_logins", 5]}, now + timedelta(minutes=15), None]},
                      "failed_logins": {"$cond": [{"$gte": ["$failed_logins", 5]}, 0, "$failed_logins"]}}}])
        raise invalid
    current = await db.users.find_one_and_update(target, {"$set": {
        "failed_logins": 0, "locked_until": None, "updated_at": now}}, return_document=ReturnDocument.AFTER)
    if not current:
        raise invalid
    return begin(current, response)


@application.get("/me")
async def status(user: dict = Depends(applicant)):
    return snapshot(user)


def editable(user):
    return {"_id": user["_id"], "role": "partner", "status": "pending",
            "token_version": user["token_version"], "deleted_at": {"$exists": False},
            "partner.documents_file_ids": {"$size": 0}}


@application.patch("/profile")
async def profile(payload: Profile, user: dict = Depends(applicant)):
    updated = await get_db().users.find_one_and_update(editable(user), {"$set": {
        "phone": "+91" + payload.phone[-10:], "partner.date_of_birth": payload.date_of_birth,
        "partner.vehicle_available": payload.vehicle_available, "updated_at": utcnow()}},
        return_document=ReturnDocument.AFTER)
    if not updated:
        raise HTTPException(409, "This application is already under review or closed.")
    return snapshot(updated)


async def read_document(file, label):
    data = await file.read(LIMIT + 1)
    if not data or len(data) > LIMIT:
        raise HTTPException(413, "Each document must be nonempty and at most 5 MB.")
    for magic, mime, suffix in [(b"%PDF-", "application/pdf", "pdf"),
                                (b"\xff\xd8\xff", "image/jpeg", "jpg"),
                                (b"\x89PNG\r\n\x1a\n", "image/png", "png")]:
        if file.content_type == mime and data.startswith(magic):
            return (label + "-" + secrets.token_hex(12) + "." + suffix, mime, data)
    raise HTTPException(415, "Choose a PDF, JPEG or PNG matching its file type.")


@application.post("/documents", status_code=201)
async def submit(identity: UploadFile, licence: UploadFile | None = None, user: dict = Depends(applicant)):
    details = user.get("partner", {})
    if user["status"] != "pending" or details.get("documents_file_ids"):
        raise HTTPException(409, "This application is already under review or closed.")
    if not user.get("phone") or not details.get("date_of_birth") or "vehicle_available" not in details:
        raise HTTPException(409, "Save your details before uploading documents.")
    documents = [await read_document(identity, "identity")]
    if licence is not None:
        documents.append(await read_document(licence, "licence"))
    db = get_db()
    bucket = AsyncGridFSBucket(db)
    meta = {"kind": "partner_document", "owner_id": user["_id"], "private": True}
    links = []

    async def link(session):
        target = {**editable(user), "updated_at": user["updated_at"]}
        updated = await db.users.find_one_and_update(target, {"$set": {
            "partner.documents_file_ids": [item["_id"] for item in links], "updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER, session=session)
        if not updated:
            raise HTTPException(409, "Application changed. Refresh to see the latest status.")
        await db.files.insert_many(links, session=session)
        return snapshot(updated)

    # GridFS bytes are outside the transaction. Keep them on an uncertain commit.
    linking = False
    try:
        for name, mime, data in documents:
            blob = await bucket.upload_from_stream(name, data, metadata={**meta, "contentType": mime})
            links.append(new_doc(_id=ObjectId(), filename=name, contentType=mime, length=len(data),
                                 metadata=meta, gridfs_id=blob))
        linking = True
        async with db.client.start_session() as session:
            return await session.with_transaction(link)
    except Exception as error:
        if not linking or isinstance(error, HTTPException):
            for item in links:
                await bucket.delete(item["gridfs_id"])
        raise

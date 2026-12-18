"""Mobile login requests. Only the encrypted demo outbox receives the code."""
import hmac
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.config import settings
from app.core.responses import ApiError, error_body, ok
from app.core.secure_fields import protect_text
from app.db.mongo import get_db

otp_router = APIRouter()
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


def now_utc():
    # Mongo returns naive UTC datetimes with millisecond precision.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def digest(*parts):
    return hmac.digest(settings.otp_secret.encode(), "|".join(parts).encode(), "sha256").hex()


def valid_uuid(value, error):
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise ApiError(422, error, "A valid UUID is required.") from None


def restrictions(buckets, current, now):
    waits = []
    for bucket, limit in zip(buckets, (50, 10, 5)):
        for field, maximum in (("sends", limit), ("failures", 5)):
            history = [t for t in bucket.get(field, []) if t > now - HOUR]
            bucket[field] = history
            if len(history) >= maximum:
                waits.append((history[-maximum] + HOUR, "OTP_RATE_LIMITED"))
    phone = buckets[1]
    for field, seconds in (("sends", 30), ("failures", 10)):
        if phone[field]:
            waits.append((phone[field][-1] + timedelta(seconds=seconds), "OTP_COOLDOWN"))
    if current.get("blocked_until"):
        waits.append((current["blocked_until"], "OTP_VERIFICATION_BLOCKED"))
    if waits:
        until, reason = max(waits)
        if until > now:
            return error_body(reason, "Please wait before requesting another OTP.",
                              math.ceil((until - now).total_seconds()))


async def issue(db, session, phone, device, ip, key):
    now = now_utc()
    retry_id = digest("retry", key)
    fingerprint = digest("request", phone, device)
    previous = await db.rate_limits.find_one({"_id": retry_id}, session=session)
    if previous and previous["delete_at"] > now:
        if previous["fingerprint"] != fingerprint:
            raise ApiError(409, "KEY_REUSED", "Use a new request key.")
        return previous["outcome"]

    ids = [digest("ip", ip), digest("phone", phone), digest("pair", phone, device)]
    buckets = [await db.rate_limits.find_one({"_id": k}, session=session)
               or {"_id": k, "created_at": now} for k in ids]
    selector = {"phone": phone, "purpose": "mobile_login"}
    current = await db.otp_codes.find_one(selector, session=session) or {}
    denial = restrictions(buckets, current, now)
    if denial:
        outcome = {"status": 429, "body": denial}
    else:
        verification_id = str(uuid4())
        code = f"{secrets.randbelow(1000000):06d}"
        try:
            ciphertext = protect_text("Your Bitezy login code is " + code)
        except (ValueError, OSError):
            # A known pre-delivery failure invalidates the previous challenge.
            await db.otp_codes.delete_one(selector, session=session)
            outcome = {"status": 503, "body": error_body(
                "OTP_DELIVERY_FAILED", "Could not send the code. Try again.", 10)}
            field = "failures"
        else:
            expiry = now + timedelta(minutes=5)
            attempts = 0 if current.get("blocked_until") else current.get("attempts", 0)
            await db.otp_codes.replace_one(selector, {
                **selector, "verification_id": verification_id,
                "otp_hash": digest("otp", verification_id, code), "attempts": attempts,
                "created_at": now, "updated_at": now, "expires_at": expiry, "delete_at": expiry,
            }, upsert=True, session=session)
            await db.fake_outbox.insert_one({
                "channel": "sms", "to": phone, "body": ciphertext, "encrypted": True,
                "subject": "Mobile login", "created_at": now, "updated_at": now,
                "delete_at": now + DAY,
            }, session=session)
            outcome = {"status": 200, "body": ok({
                "verification_id": verification_id, "expires_in": 300, "resend_after": 30,
            }, "OTP sent successfully")}
            field = "sends"
        # Shared bucket writes force simultaneous requests to retry on conflict.
        for bucket in buckets:
            bucket[field].append(now)
            bucket.update(updated_at=now, delete_at=now + HOUR)
            await db.rate_limits.replace_one({"_id": bucket["_id"]}, bucket,
                                             upsert=True, session=session)

    await db.rate_limits.replace_one({"_id": retry_id}, {
        "_id": retry_id, "fingerprint": fingerprint, "outcome": outcome,
        "created_at": now, "updated_at": now, "delete_at": now + HOUR,
    }, upsert=True, session=session)
    return outcome


@otp_router.post("/auth/otp/request")
async def request_otp(request: Request, payload: dict, idempotency_key: str | None = Header(None)):
    raw = payload.get("phone")
    phone = raw.replace(" ", "").removeprefix("+91") if isinstance(raw, str) else ""
    if not re.fullmatch("[6-9][0-9]{9}", phone):
        raise ApiError(422, "INVALID_PHONE", "Enter a valid Indian mobile number.")
    device = valid_uuid(payload.get("device_id"), "INVALID_DEVICE_ID")
    key = valid_uuid(idempotency_key, "INVALID_REQUEST_KEY")
    if len(settings.otp_secret) < 32 or settings.otp_secret == settings.jwt_secret:
        raise ApiError(503, "OTP_UNAVAILABLE", "Mobile login is not configured.")
    db = get_db()
    ip = request.client.host if request.client else "unknown"

    async def transaction(session):
        return await issue(db, session, "+91" + phone, device, ip, key)

    try:
        async with db.client.start_session() as session:
            for attempt in range(3):
                try:
                    result = await session.with_transaction(transaction)
                    break
                except DuplicateKeyError:
                    # Two requests may create the same new bucket concurrently.
                    if attempt == 2:
                        raise
    except PyMongoError:
        raise ApiError(500, "INTERNAL_SERVER_ERROR", "Could not request a code.") from None
    body = result["body"]
    headers = {"Retry-After": str(body["retry_after"])} if "retry_after" in body else {}
    return JSONResponse(body, status_code=result["status"], headers=headers)

"""Admin-only HTTP safety and explicit read-side disclosure controls."""
import re
from urllib.parse import urlsplit

from bson import ObjectId
from fastapi import Query, Request, HTTPException
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.responses import error_body
from app.core.serialization import document
from app.db.mongo import get_db

ADMIN_PATH = "/api/v1/admin"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
USER_SUMMARY = {
    "name": 1, "email": 1, "phone": 1, "role": 1, "status": 1,
    "wallet_balance_paise": 1, "block_reason": 1, "created_at": 1, "updated_at": 1,
    "partner.online": 1, "partner.vehicle": 1, "partner.documents_file_ids": 1,
    "partner.cash_in_hand_paise": 1, "partner.rejection_reason": 1,
}
ORDER_SUMMARY = {
    "order_no": 1, "status": 1, "created_at": 1, "updated_at": 1,
    "customer_id": 1, "partner_id": 1, "items": 1, "bill": 1, "payment": 1,
    "pickup_address": 1, "address": 1, "instructions": 1, "accept_by": 1,
    "cancelled_by": 1, "cancel_reason": 1, "refund_paise": 1, "tip_paise": 1,
    "prep_time_min": 1, "otp_locked": 1, "otp_attempts": 1,
    "proof_photo_id": 1, "drop_photo_file_id": 1, "status_history": 1,
}
CATALOG_SAMPLE = {
    "menu_items": {"name": 1, "restaurant_name": 1, "price_paise": 1, "item_type": 1, "in_stock": 1},
    "categories": {"name": 1, "hidden": 1, "order": 1},
    "cuisines": {"name": 1, "hidden": 1},
}
OUTBOX_SUMMARY = {"channel": 1, "subject": 1, "order_id": 1, "created_at": 1, "encrypted": 1}
# Old logs can contain whole documents; redact credential fields before returning them.
PRIVATE_KEYS = {
    "password", "password_hash", "password_reset", "email_verification",
    "access_token", "refresh_token", "jwt", "jwt_secret", "otp_secret",
    "token", "token_hash", "token_version", "mailbox_hash", "tracking_token_hash",
    "delivery_otp_hash", "delivery_otp", "otp", "otp_hash", "code_hash",
    "secret", "verification_token", "reset_token", "encrypted_body", "admin_login_otp", "otp_code", "verification_code",
}


def redact(value):
    if isinstance(value, dict):
        return {key: redact(item) for key, item in value.items()
                if key.lower() not in PRIVATE_KEYS}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def referer_origin(referer):
    try:
        url = urlsplit(referer)
        return f"{url.scheme}://{url.netloc}" if url.scheme in {"http", "https"} and url.netloc else ""
    except ValueError:
        return ""


async def admin_boundary(request: Request, call_next):
    """Reject untrusted browser write origins; CLI requests still need valid admin credentials."""
    path = request.url.path
    if path != ADMIN_PATH and not path.startswith(ADMIN_PATH + "/"):
        return await call_next(request)
    if request.method not in SAFE_METHODS:
        origin = request.headers.get("origin")
        ref = request.headers.get("referer")
        if origin is None and ref is not None:
            origin = referer_origin(ref)
        own_origin = f"{request.url.scheme}://{request.url.netloc}"
        trusted = {item.rstrip("/") for item in settings.cors_origin_list if item != "*"}
        trusted.add(own_origin)
        if ((origin is not None and origin not in trusted)
                or (origin is None and request.headers.get("sec-fetch-site") == "cross-site")):
            return JSONResponse(error_body("FORBIDDEN", "Untrusted browser origin."), status_code=403,
                                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
    result = await call_next(request)
    result.headers["Cache-Control"] = "no-store"
    result.headers["X-Content-Type-Options"] = "nosniff"
    return result


def register_audit_routes(portal):
    @portal.get("/audit-history")
    async def audit_history(q: str = Query("", max_length=100), page: int = Query(1, ge=1, le=10000)):
        """Read-only, paginated audit history; search text is always treated literally."""
        db = get_db()
        query = {}
        if term := q.strip():
            literal = {"$regex": re.escape(term), "$options": "i"}
            clauses = [{key: literal} for key in ("action", "reason", "target.type", "actor_role")]
            clauses.append({"target.id": term})
            if ObjectId.is_valid(term):
                clauses.extend([{"actor_id": ObjectId(term)}, {"target.id": ObjectId(term)}])
            query = {"$or": clauses}
        total = await db.audit_logs.count_documents(query)
        rows = await db.audit_logs.find(query).sort([("created_at", -1), ("_id", -1)]).skip((page - 1) * 25).limit(25).to_list(25)
        return document({"items": redact(rows), "total": total, "page": page, "page_size": 25})

def validate_catalog_write(payload):
    """Safely validate the older raw catalogue endpoints used by stock toggles."""
    def check_keys(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if "." in key or key.startswith("$") or "\x00" in key:
                    raise HTTPException(422, "Invalid catalogue field name.")
                check_keys(item)
        elif isinstance(value, list):
            for item in value:
                check_keys(item)
    check_keys(payload)
    for key in ("in_stock", "deleted", "hidden", "active"):
        if key in payload and type(payload[key]) is not bool:
            raise HTTPException(422, f"{key} must be true or false.")
    for key in ("price_paise", "combo_price_paise"):
        if key in payload and (type(payload[key]) is not int or not 1 <= payload[key] <= 10_000_000):
            raise HTTPException(422, "Price must be a positive integer amount in paise.")
    for key in ("name", "restaurant_name"):
        if key in payload and (not isinstance(payload[key], str) or not payload[key].strip()):
            raise HTTPException(422, f"{key} must be nonempty text.")
    for key in ("category_ids", "item_ids"):
        if key in payload and (not isinstance(payload[key], list) or not all(
                isinstance(value, (str, ObjectId)) and ObjectId.is_valid(value) for value in payload[key])):
            raise HTTPException(422, f"{key} must be a list of valid IDs.")

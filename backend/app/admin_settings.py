"""Validated, audited updates to the existing single platform settings document."""
from datetime import datetime, timedelta, timezone
from math import isfinite

from fastapi import HTTPException, Query

from app.admin_operations import atomic, audit, valid_reason
from app.admin_security import redact
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import utcnow

MONEY_MAX = 10_000_000  # demo safety bound per fee/rate/limit, in integer paise
MONEY_FIELDS = {
    "fees": {"platform_paise", "packaging_paise", "delivery_per_km_paise", "min_delivery_paise"},
    "partner_rates": {"base_paise", "per_km_paise"},
}
INTEGER_FIELDS = {
    "partner_cash_limit_paise": (0, MONEY_MAX),
    "order_timeout_min": (1, 1440),
    "otp_radius_m": (1, 1000),
    "complaint_window_hrs": (1, 720),
}
FIELDS = {*MONEY_FIELDS, *INTEGER_FIELDS, "default_pickup_address", "gst_pct"}
HISTORY_QUERY = {"action": "settings.update", "target.type": "settings", "target.id": "platform"}


def invalid(message):
    raise HTTPException(422, message)


def integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        invalid(f"{name} must be a whole number between {low} and {high}.")
    return value


def object_patch(value, permitted, name):
    if not isinstance(value, dict) or not value or set(value) - permitted:
        invalid(f"{name} must contain only supported fields: {', '.join(sorted(permitted))}.")
    return value


def text_field(value, name, limit, empty=False):
    if not isinstance(value, str) or len(value.strip()) > limit or (not empty and not value.strip()):
        invalid(f"{name} must be {'up to ' if empty else '1–'}{limit} characters.")
    return value.strip()


def point(value):
    value = object_patch(value, {"type", "coordinates"}, "Pickup location")
    coords = value.get("coordinates")
    if value.get("type") != "Point" or not isinstance(coords, list) or len(coords) != 2:
        invalid("Pickup location must be a GeoJSON Point with [longitude, latitude].")
    for coord, bound in zip(coords, (180, 90)):
        if type(coord) not in (int, float) or not -bound <= coord <= bound or not isfinite(coord):
            invalid("Pickup longitude must be between -180 and 180, latitude between -90 and 90.")
    return {"type": "Point", "coordinates": coords}


def pickup_patch(current, supplied):
    values = object_patch(supplied, {"line", "label", "landmark", "location"}, "Pickup address")
    result = dict(current or {})
    for key, value in values.items():
        if key == "location":
            result[key] = point(value)
        else:
            result[key] = text_field(value, f"Pickup {key}", 20 if key == "label" else 200, key == "landmark")
    text_field(result.get("line"), "Pickup address", 200)
    point(result.get("location"))
    return result


def utc_revision(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            invalid("Invalid expected_updated_at timestamp.")
    if not isinstance(value, datetime):
        invalid("expected_updated_at must be a timestamp.")
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def update_platform_settings(payload, actor):
    unknown = set(payload) - FIELDS - {"reason", "expected_updated_at"}
    if unknown:
        invalid("Unsupported settings: " + ", ".join(sorted(unknown)))
    supplied = {key: value for key, value in payload.items() if key in FIELDS}
    if not supplied:
        invalid("No supported settings supplied.")
    # Legacy admin clients can omit the metadata; the new UI always sends both.
    reason = "Platform settings updated (legacy admin request)"
    if "reason" in payload:
        if not isinstance(payload["reason"], str):
            invalid("A reason of 1–500 characters is required.")
        reason = valid_reason(payload["reason"])
    expected = utc_revision(payload["expected_updated_at"]) if "expected_updated_at" in payload else None
    if "gst_pct" in supplied:
        # Checkout currently uses a fixed simulated rate, not a settings field.
        gst = supplied.pop("gst_pct")
        if type(gst) not in (int, float) or gst != 5:
            invalid("The current demo checkout uses fixed 5% GST; coordinate changes with the customer team.")
    db = get_db()

    async def work(session):
        current = await db.settings.find_one({"_id": "platform"}, session=session)
        if not current:
            raise HTTPException(409, "Platform settings are not initialized. Run the existing seed first.")
        previous_stamp = current.get("updated_at")
        if expected is not None and (not previous_stamp or utc_revision(previous_stamp) != expected):
            raise HTTPException(409, "Settings changed since you opened them. Refresh before editing again.")
        changes = {}
        for key, value in supplied.items():
            if key in MONEY_FIELDS:
                partial = object_patch(value, MONEY_FIELDS[key], key)
                updated = {**(current.get(key) or {}), **{
                    name: integer(amount, name, 0, MONEY_MAX) for name, amount in partial.items()
                }}
            elif key in INTEGER_FIELDS:
                updated = integer(value, key, *INTEGER_FIELDS[key])
            else:
                updated = pickup_patch(current.get(key), value)
            if current.get(key) != updated:
                changes[key] = updated
        if not changes:
            return document(redact(current))
        stamp = max(utcnow(), utc_revision(previous_stamp) + timedelta(milliseconds=1)) if previous_stamp else utcnow()
        await db.settings.update_one({"_id": "platform"}, {"$set": {
            **changes, "updated_at": stamp, "updated_by": actor["_id"],
        }}, session=session)
        await audit(db, session, actor, "settings.update", "settings", "platform",
                    {key: current.get(key) for key in changes}, changes, reason)
        return document(redact(await db.settings.find_one({"_id": "platform"}, session=session)))

    return await atomic(work)


def register_settings_routes(portal):
    @portal.get("/settings/history")
    async def history(page: int = Query(1, ge=1, le=10000)):
        db = get_db()
        total = await db.audit_logs.count_documents(HISTORY_QUERY)
        rows = await db.audit_logs.find(HISTORY_QUERY, {
            "actor_id": 1, "created_at": 1, "reason": 1, "before": 1, "after": 1,
        }).sort([("created_at", -1), ("_id", -1)]).skip((page - 1) * 25).limit(25).to_list(25)
        return document({"items": redact(rows), "total": total, "page": page, "page_size": 25})

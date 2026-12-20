"""Partner availability and order previews. No customer address leaves the preview API."""
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from pymongo import ReturnDocument

from app.core.deps import require_role
from app.db.mongo import get_db

IST = timezone(timedelta(hours=5, minutes=30))
ACTIVE = ["ready", "picked_up"]
partner_only = Depends(require_role("partner"))


class Coordinates(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)

    def point(self):
        return {"type": "Point", "coordinates": [self.longitude, self.latitude]}


class Availability(BaseModel):
    model_config = ConfigDict(extra="forbid")
    online: StrictBool
    location: Coordinates | None = None


def active_account(user):
    return {"_id": user["_id"], "role": "partner", "status": "active",
            "deleted_at": {"$exists": False}, "token_version": user.get("token_version", 0)}


def require_available(user):
    details = user.get("partner", {})
    if not details.get("online") or not details.get("last_location"):
        raise HTTPException(409, "Go online with location sharing to receive orders.")


async def save(user, values, clear=False):
    update = {"$set": {**values, "updated_at": datetime.now(timezone.utc)}}
    if clear:
        update["$unset"] = {"partner.last_location": ""}
    result = await get_db().users.find_one_and_update(
        active_account(user), update, projection={"partner": 1}, return_document=ReturnDocument.AFTER)
    if not result:
        raise HTTPException(403, "Your account is no longer available for deliveries.")
    details = result["partner"]
    return {"online": details["online"], "sharing": bool(details.get("last_location"))}


async def change_status(payload: Availability, user: dict = partner_only):
    if payload.online and not payload.location:
        raise HTTPException(422, "Turn on location sharing before going online.")
    values = {"partner.online": payload.online}
    if payload.location:
        values["partner.last_location"] = payload.location.point()
    return await save(user, values, clear=not payload.location)


async def set_location(payload: Coordinates, user: dict = partner_only):
    return await save(user, {"partner.last_location": payload.point()})


async def stop_location(user: dict = partner_only):
    return await save(user, {}, clear=True)


async def dashboard(user: dict = partner_only):
    db = get_db()
    now = datetime.now(IST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = {"$gte": start, "$lt": start + timedelta(days=1)}
    owner = {"partner_id": user["_id"]}
    active = await db.orders.find_one({**owner, "status": {"$in": ACTIVE}},
                                      {"order_no": 1, "status": 1})
    if active:
        active["id"] = str(active.pop("_id"))
    count = await db.orders.count_documents({**owner, "status": "delivered",
        "status_history": {"$elemMatch": {"status": "delivered", "at": today}}})
    totals = await db.partner_earnings.aggregate([
        {"$match": {**owner, "created_at": today}},
        {"$group": {"_id": None, "pay": {"$sum": "$total_paise"}}}])
    summary = await totals.to_list(1)
    details = user.get("partner", {})
    return {"name": user["name"], "online": details.get("online", False),
            "sharing": bool(details.get("last_location")), "active": active,
            "cash": details.get("cash_in_hand_paise", 0), "completed": count,
            "earned": summary[0]["pay"] if summary else 0}


async def eligible(db, user, session=None):
    settings = await db.settings.find_one({"_id": "platform"}, session=session) or {}
    remaining = settings.get("partner_cash_limit_paise", 200000) - user["partner"].get("cash_in_hand_paise", 0)
    return {"status": "ready", "partner_id": None, "$or": [
        {"payment.method": "wallet", "payment.to_collect_paise": 0},
        {"payment.method": "cod", "payment.to_collect_paise": {"$lte": remaining}}]}


async def available_orders(user: dict = partner_only):
    require_available(user)
    db = get_db()
    if await db.orders.find_one({"partner_id": user["_id"], "status": {"$in": ACTIVE}}, {"_id": 1}):
        return []
    query = await eligible(db, user)
    fields = {"order_no": 1, "pickup_address.line": 1, "items.qty": 1,
              "payment.method": 1, "payment.to_collect_paise": 1, "quoted_earnings_paise": 1}
    # No customer-provided address, notes, phone, coordinates or verification data.
    orders = await db.orders.aggregate([
        {"$match": query},
        {"$set": {"ready_since": {"$max": {"$map": {
            "input": {"$filter": {"input": "$status_history", "as": "event",
                                  "cond": {"$eq": ["$$event.status", "ready"]}}},
            "as": "event", "in": "$$event.at"}}}}},
        {"$sort": {"ready_since": 1, "_id": 1}}, {"$limit": 50}, {"$project": fields}])
    return [{"id": str(o["_id"]), "number": o["order_no"], "pickup": o["pickup_address"]["line"],
             "items": sum(i["qty"] for i in o["items"]), "method": o["payment"]["method"],
             "cash": o["payment"]["to_collect_paise"], "quote": o.get("quoted_earnings_paise")}
            async for o in orders]


async def claim(order_id: str, user: dict = partner_only):
    if not ObjectId.is_valid(order_id):
        raise HTTPException(422, "Invalid order ID.")
    db = get_db()

    async def reserve(session):
        # Serialize claims for this partner as well as competing claims for this order.
        current = await db.users.find_one_and_update(
            active_account(user), {"$currentDate": {"updated_at": True}},
            return_document=ReturnDocument.AFTER, session=session)
        if not current:
            raise HTTPException(403, "Your account is no longer active.")
        require_available(current)
        owner = {"partner_id": user["_id"]}
        if await db.orders.find_one({**owner, "status": {"$in": ACTIVE}}, {"_id": 1}, session=session):
            raise HTTPException(409, "Finish or release your current delivery first.")
        query = await eligible(db, current, session)
        now = datetime.now(timezone.utc)
        order = await db.orders.find_one_and_update(
            {**query, "_id": ObjectId(order_id)},
            {"$set": {**owner, "updated_at": now}, "$push": {"status_history": {
                "status": "ready", "at": now, "event": "claimed", "by_user_id": user["_id"]}}},
            session=session, return_document=ReturnDocument.AFTER,
            projection={"_id": 0, "order_no": 1, "status": 1})
        if not order:
            raise HTTPException(409, "Order unavailable or above your cash limit.")
        return order

    async with db.client.start_session() as session:
        return await session.with_transaction(reserve)


class Release(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=300)


async def release(order_id: str, payload: Release, user: dict = partner_only):
    if not ObjectId.is_valid(order_id):
        raise HTTPException(422, "Invalid order ID.")
    db = get_db()
    target = ObjectId(order_id)

    async def unassign(session):
        now = datetime.now(timezone.utc)
        result = await db.orders.update_one(
            {"_id": target, "partner_id": user["_id"], "status": "ready"},
            {"$set": {"partner_id": None, "updated_at": now},
             "$push": {"status_history": {"status": "ready", "event": "released",
                                          "by_user_id": user["_id"], "at": now}}},
            session=session)
        if not result.modified_count:
            raise HTTPException(409, "Only your assigned order can be released before pickup.")
        # Keep private reasons out of the customer-visible status history.
        await db.audit_logs.insert_one({
            "actor_id": user["_id"], "action": "partner.release", "reason": payload.reason,
            "target": {"type": "order", "id": target}, "created_at": now, "updated_at": now
        }, session=session)
        return {"released": True}

    async with db.client.start_session() as session:
        return await session.with_transaction(unassign)

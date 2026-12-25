"""Customer account, checkout and order routes.

Uses the shared collections and order statuses exactly as they are (placed → accepted → preparing →
ready → picked_up → delivered, or cancelled). Admin and partner routes live elsewhere.
"""
import hashlib
import hmac
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from bson import ObjectId
from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile
from gridfs import AsyncGridFSBucket
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pymongo.errors import DuplicateKeyError

from app.admin_operations import atomic, balance_change, order_money
from app.order_timeout import DEFAULT_TIMEOUT_MIN, valid_timeout_minutes
from app.core.config import settings
from app.core.demo import demo_allowed
from app.core.security import verify_password
from app.email_auth import password_hash
from starlette.concurrency import run_in_threadpool
from app.core.deps import public_user, require_role
from app.core.responses import EnvelopeRoute
from app.core.secure_fields import protect_text, reveal_text
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import (check_customization, combo_parts_available, new_doc, oid, put_line_in_cart, utcnow,
                         write_fake_message)

customer_app = APIRouter(prefix="/customer", route_class=EnvelopeRoute)
Customer = Depends(require_role("customer"))

SERVICE_RADIUS_KM = 15       # demo delivery area around the single pickup point
GST_PERCENT = 5              # GST on restaurant food in India
ACTIVE = ["placed", "accepted", "preparing", "ready", "picked_up"]


# ---------- addresses ----------

class AddressInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(default="Home", min_length=1, max_length=20)
    line: str = Field(min_length=5, max_length=200)
    landmark: str = Field(default="", max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    make_default: bool = False


def km_between(a: list, b: list) -> float:
    """Straight-line distance between two [longitude, latitude] points."""
    lng1, lat1, lng2, lat2 = map(math.radians, [a[0], a[1], b[0], b[1]])
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


async def pickup_point(session=None) -> dict:
    config = await get_db().settings.find_one({"_id": "platform"}, session=session)
    if not config or not config.get("default_pickup_address"):
        raise HTTPException(409, "The pickup point is not set up yet.")
    return config


async def address_doc(payload: AddressInput) -> dict:
    config = await pickup_point()
    point = [payload.longitude, payload.latitude]
    if km_between(point, config["default_pickup_address"]["location"]["coordinates"]) > SERVICE_RADIUS_KM:
        raise HTTPException(422, f"We deliver within {SERVICE_RADIUS_KM} km of our pickup location.")
    return {"label": payload.label.strip(), "line": payload.line.strip(), "landmark": payload.landmark.strip(),
            "location": {"type": "Point", "coordinates": point}}


PREP_MIN, HANDOVER_MIN, MIN_PER_KM = 20, 5, 4     # demo assumptions: kitchen time, pickup handover, city riding


def eta_range(km: float, prep: int | None = None) -> list[int]:
    """A friendly range like 30-40 minutes: kitchen time + handover + about 4 minutes per km."""
    low = (prep or PREP_MIN) + HANDOVER_MIN + math.ceil(km * MIN_PER_KM)
    low = 5 * math.ceil(low / 5)
    return [low, low + 10]


def addresses_out(user: dict) -> list:
    # The first saved address is the default one.
    return [{**document(a), "is_default": i == 0} for i, a in enumerate(user.get("addresses", []))]


@customer_app.get("/delivery-estimate")
async def delivery_estimate(address_id: str | None = None, user: dict = Customer):
    """Time and fee to an address (the default one if none is given), for the menu header."""
    saved = user.get("addresses", [])
    address = next((a for a in saved if str(a["_id"]) == address_id), None) if address_id else (saved[0] if saved else None)
    if not address:
        return None
    config = await pickup_point()
    fees = config.get("fees", {})
    km = km_between(config["default_pickup_address"]["location"]["coordinates"], address["location"]["coordinates"])
    if km > SERVICE_RADIUS_KM:
        raise HTTPException(422, f"This address is outside the {SERVICE_RADIUS_KM} km delivery area of our current pickup location.")
    return {"address_id": str(address["_id"]), "label": address["label"], "line": address["line"], "distance_km": round(km, 1),
            "eta_min": eta_range(km),
            "delivery_fee_paise": max(int(fees.get("min_delivery_paise", 2000)), round(km * int(fees.get("delivery_per_km_paise", 800))))}


@customer_app.get("/addresses")
async def list_addresses(user: dict = Customer):
    return addresses_out(user)


@customer_app.post("/addresses", status_code=201)
async def add_address(payload: AddressInput, user: dict = Customer):
    entry = {"_id": ObjectId(), **await address_doc(payload)}
    push = {"$each": [entry], **({"$position": 0} if payload.make_default else {})}
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"], "addresses.9": {"$exists": False}},
        {"$push": {"addresses": push}, "$set": {"updated_at": utcnow()}}, return_document=True)
    if not updated:
        raise HTTPException(409, "You can save up to 10 addresses.")
    return addresses_out(updated)


@customer_app.patch("/addresses/{address_id}")
async def edit_address(address_id: str, payload: AddressInput, user: dict = Customer):
    fields = await address_doc(payload)
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"], "addresses._id": oid(address_id)},
        {"$set": {**{f"addresses.$.{k}": v for k, v in fields.items()}, "updated_at": utcnow()}}, return_document=True)
    if not updated:
        raise HTTPException(404, "Address not found.")
    if payload.make_default:
        return await make_default(address_id, {**user, "addresses": updated["addresses"]})
    return addresses_out(updated)


@customer_app.post("/addresses/{address_id}/default")
async def make_default(address_id: str, user: dict = Customer):
    target = oid(address_id)
    current = user.get("addresses", [])
    chosen = next((a for a in current if a.get("_id") == target), None)
    if not chosen:
        raise HTTPException(404, "Address not found.")
    reordered = [chosen] + [a for a in current if a.get("_id") != target]
    # Only write if nobody changed the list since we read it.
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"], "addresses": current},
        {"$set": {"addresses": reordered, "updated_at": utcnow()}}, return_document=True)
    if not updated:
        raise HTTPException(409, "Your addresses changed. Try again.")
    return addresses_out(updated)


@customer_app.delete("/addresses/{address_id}")
async def delete_address(address_id: str, user: dict = Customer):
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"], "addresses._id": oid(address_id)},
        {"$pull": {"addresses": {"_id": oid(address_id)}}, "$set": {"updated_at": utcnow()}}, return_document=True)
    if not updated:
        raise HTTPException(404, "Address not found.")
    return addresses_out(updated)


# ---------- checkout ----------

def indian_mobile(value: str) -> str:
    digits = re.sub(r"[\s-]", "", value)
    digits = digits[3:] if digits.startswith("+91") else digits
    if not re.fullmatch(r"[6-9][0-9]{9}", digits):
        raise ValueError("Enter a 10-digit Indian mobile number")
    return "+91" + digits


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    phone: str

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value: str) -> str:
        return indian_mobile(value)


class CheckoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address_id: str
    payment_method: Literal["cod", "wallet"]
    tip_paise: int = Field(default=0, ge=0, le=50000)
    instructions: str = Field(default="", max_length=300)
    no_cutlery: bool = False
    allergy_note: str = Field(default="", max_length=200)
    scheduled_for: datetime | None = None          # deliver later; None = as soon as possible
    recipient: Recipient | None = None            # someone else receives the food
    save_recipient: bool = False
    gift_message: str = Field(default="", max_length=200)
    hide_prices: bool = False                     # the recipient's copy shows no prices
    leave_at_door: bool = False                   # prepaid only; the handover code is still needed


def check_extras(payload: CheckoutInput) -> datetime | None:
    """Rules for the optional checkout choices. Returns the scheduled time in UTC, if any."""
    if payload.leave_at_door and payload.payment_method != "wallet":
        raise HTTPException(422, "Leave at the door works only for prepaid (wallet) orders.")
    if (payload.gift_message.strip() or payload.hide_prices) and not payload.recipient:
        raise HTTPException(422, "Add the recipient's name and phone for a gift order.")
    when = payload.scheduled_for
    if when is None:
        return None
    when = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if not now + timedelta(minutes=45) <= when <= now + timedelta(days=2):
        raise HTTPException(422, "Schedule between 45 minutes and 2 days from now.")
    local = when + timedelta(hours=5, minutes=30)       # the kitchen runs on India time
    if not 11 <= local.hour < 23:
        raise HTTPException(422, "The kitchen delivers between 11 am and 11 pm.")
    return when.replace(tzinfo=None)


class PlaceOrderInput(CheckoutInput):
    expected_total_paise: int = Field(ge=0)   # what the customer saw; a different server total means prices changed


async def build_checkout(user: dict, payload: CheckoutInput, session=None, config=None) -> dict:
    """Work out the real bill from the cart and current menu. The browser never sends prices."""
    db = get_db()
    cart = await db.carts.find_one({"user_id": user["_id"]}, session=session)
    if not cart or not cart.get("items"):
        raise HTTPException(400, "Your cart is empty.")
    address = next((a for a in user.get("addresses", []) if str(a.get("_id")) == payload.address_id), None)
    if not address:
        raise HTTPException(404, "Choose a saved delivery address.")
    config = config if config is not None else await pickup_point(session=session)
    items, subtotal = [], 0
    for line in cart["items"]:
        dish = await db.menu_items.find_one({"_id": line["menu_item_id"], "deleted": {"$ne": True}}, session=session)
        if not dish or not dish.get("in_stock"):
            raise HTTPException(409, f"{dish['name'] if dish else 'A meal'} is sold out. Remove it from your cart.")
        members = [dish]
        if dish.get("item_type") == "combo":
            if not await combo_parts_available(db, dish):
                raise HTTPException(409, f"Something in {dish['name']} is sold out. Remove it from your cart.")
            members = await db.menu_items.find({"_id": {"$in": dish["item_ids"]}}, session=session).to_list(None)
        try:
            unit = check_customization(dish, line.get("choices") or {}, line.get("add_ons") or [])
        except HTTPException as problem:
            raise HTTPException(409, f"{dish['name']}: {problem.detail}. The menu changed; remove it and add it again.")
        total = unit * line["qty"]
        subtotal += total
        items.append({"menu_item_id": dish["_id"], "qty": line["qty"], "choices": line.get("choices") or {},
                      "add_ons": line.get("add_ons") or [], "note": line.get("note", ""),
                      "name": dish["name"], "restaurant_name": dish["restaurant_name"], "food_type": dish["food_type"],
                      "price_paise": unit, "line_total_paise": total,
                      "meals": [{"menu_item_id": m["_id"], "name": m["name"], "restaurant_name": m["restaurant_name"]} for m in members]})
    fees = config.get("fees", {})
    km = km_between(config["default_pickup_address"]["location"]["coordinates"], address["location"]["coordinates"])
    if km > SERVICE_RADIUS_KM:
        raise HTTPException(422, f"This address is outside the {SERVICE_RADIUS_KM} km delivery area of our current pickup location.")
    delivery = max(int(fees.get("min_delivery_paise", 2000)), round(km * int(fees.get("delivery_per_km_paise", 800))))
    packaging = int(fees.get("packaging_paise", 0)) * len(items)
    platform = int(fees.get("platform_paise", 500))
    gst = round(subtotal * GST_PERCENT / 100)
    bill = {"items_paise": subtotal, "packaging_paise": packaging, "delivery_fee_paise": delivery,
            "platform_fee_paise": platform, "gst_paise": gst, "total_paise": subtotal + packaging + delivery + platform + gst}
    payable = bill["total_paise"] + payload.tip_paise      # the tip goes to the partner and is not part of the bill
    balance = int(user.get("wallet_balance_paise", 0))
    return {"cart": cart, "items": items, "address": address, "bill": bill, "tip_paise": payload.tip_paise,
            "payable_paise": payable, "distance_km": round(km, 1), "wallet_balance_paise": balance,
            "wallet_enough": balance >= payable, "mobile_verified": bool(user.get("phone_verified_at")), "eta_min": eta_range(km)}


def checkout_out(data: dict) -> dict:
    return document({k: v for k, v in data.items() if k != "cart"})


@customer_app.post("/checkout/preview")
async def checkout_preview(payload: CheckoutInput, user: dict = Customer):
    check_extras(payload)
    return checkout_out(await build_checkout(user, payload))


@customer_app.post("/orders", status_code=201)
async def place_order(payload: PlaceOrderInput, user: dict = Customer,
                      idempotency_key: UUID = Header(alias="Idempotency-Key")):
    """Place the order in one transaction: check prices, take the wallet payment, save the order, empty the cart."""
    if not (user.get("name") or "").strip():
        raise HTTPException(422, "Add your name in Account before ordering.")
    if not user.get("phone_verified_at"):
        raise HTTPException(409, "Add and verify your mobile number before ordering, so the rider can reach you.")
    db, key = get_db(), str(idempotency_key)
    scheduled = check_extras(payload)

    async def work(session):
        # Same key again (a retry after a slow network): return the order we already made.
        earlier = await db.orders.find_one({"customer_id": user["_id"], "client_key": key}, {"tracking_token_hash": 0}, session=session)
        if earlier:
            return {"order": document(earlier), "replayed": True, "track_token": None}
        fresh = await db.users.find_one({"_id": user["_id"]}, session=session)
        config = await pickup_point(session=session)
        timeout = config.get("order_timeout_min", DEFAULT_TIMEOUT_MIN)
        if not valid_timeout_minutes(timeout):
            raise HTTPException(503, "Order acceptance timeout is not configured correctly.")
        data = await build_checkout(fresh, payload, session, config)
        if data["bill"]["total_paise"] != payload.expected_total_paise:
            raise HTTPException(409, "Prices changed since you opened checkout. Check the new total and place the order again.")
        now = utcnow()
        order_id, order_no = ObjectId(), f"BZ-{now:%y%m%d}-{secrets.token_hex(3).upper()}"
        wallet = payload.payment_method == "wallet"
        if wallet:
            if not data["wallet_enough"]:
                raise HTTPException(409, "Your demo wallet balance is too low. Choose cash on delivery.")
            balance = await balance_change(db, session, user["_id"], -data["payable_paise"])
            await db.wallet_transactions.insert_one(new_doc(
                user_id=user["_id"], type="debit", amount_paise=data["payable_paise"], reason="order_payment",
                order_id=order_id, balance_after_paise=balance, idempotency_key=f"order:{order_no}"), session=session)
        track_token = secrets.token_urlsafe(24) if payload.recipient else None
        order = new_doc(
            _id=order_id, order_no=order_no, customer_id=user["_id"], partner_id=None, client_key=key,
            created_at=now, updated_at=now, accept_by=now + timedelta(minutes=timeout),
            tracking_token_hash=hashlib.sha256(track_token.encode()).hexdigest() if track_token else None,
            items=data["items"], bill=data["bill"], tip_paise=data["tip_paise"],
            payment={"method": payload.payment_method, "wallet_used_paise": data["payable_paise"] if wallet else 0,
                     "to_collect_paise": 0 if wallet else data["payable_paise"], "status": "paid" if wallet else "pending"},
            pickup_address=config["default_pickup_address"],
            address={k: data["address"][k] for k in ("label", "line", "landmark", "location") if k in data["address"]},
            instructions=payload.instructions.strip(), no_cutlery=payload.no_cutlery, status="placed",
            allergy_note=payload.allergy_note.strip(), scheduled_for=scheduled, leave_at_door=payload.leave_at_door,
            recipient=payload.recipient.model_dump() if payload.recipient else None,
            gift_message=payload.gift_message.strip(), hide_prices=payload.hide_prices,
            status_history=[{"status": "placed", "at": now, "by_user_id": user["_id"], "event": "Order placed"}])
        await db.orders.insert_one(order, session=session)
        # Deleting the exact cart we priced makes a second, simultaneous order attempt fail.
        removed = await db.carts.delete_one({"_id": data["cart"]["_id"], "items": data["cart"]["items"]}, session=session)
        if not removed.deleted_count:
            raise HTTPException(409, "Your cart changed. Check it and try again.")
        if payload.recipient and payload.save_recipient:
            await db.users.update_one({"_id": user["_id"]}, {"$pull": {"saved_recipients": {"phone": payload.recipient.phone}}}, session=session)
            await db.users.update_one({"_id": user["_id"]}, {"$push": {"saved_recipients": {
                "$each": [payload.recipient.model_dump()], "$position": 0, "$slice": 5}}}, session=session)
        when_text = f" for {(scheduled + timedelta(hours=5, minutes=30)):%d %b, %I:%M %p}" if scheduled else ""
        await db.notifications.insert_one(new_doc(user_id=user["_id"], type="order_status", title="Order placed",
                                                  body=f"Order {order_no}{when_text} is waiting for the kitchen to accept it.",
                                                  order_id=order_id, link=f"/orders/{order_id}", read=False), session=session)
        return {"order": document({k: v for k, v in order.items() if k != "tracking_token_hash"}), "replayed": False,
                "track_token": track_token}

    result = await atomic(work)
    if payload.recipient and not result["replayed"]:
        # Demo tracking message to the person receiving the food (simulated SMS, never sent for real).
        gift = f' Message: "{payload.gift_message.strip()}"' if payload.gift_message.strip() else ""
        link = f"{settings.frontend_url.rstrip('/')}/track/{result['track_token']}"
        await write_fake_message("sms", payload.recipient.phone, "Food is on its way to you",
                                 f"{user.get('name') or 'Someone'} ordered food for you on Bitezy (order {result['order']['order_no']}).{gift} Track it: {link}",
                                 order_id=ObjectId(result["order"]["_id"]))
    result.pop("track_token", None)    # only the recipient's text carries the link
    return result


# ---------- orders ----------

def order_summary(order: dict) -> dict:
    return {"_id": str(order["_id"]), "order_no": order["order_no"], "status": order["status"],
            "created_at": order["created_at"].isoformat(), "total_paise": order["bill"]["total_paise"] + order.get("tip_paise", 0),
            "items": [f"{i['qty']} × {i['name']}" for i in order["items"]], "payment_method": order["payment"]["method"]}


@customer_app.get("/orders")
async def my_orders(user: dict = Customer, restaurant: str | None = Query(default=None, max_length=60),
                    from_date: datetime | None = Query(default=None, alias="from"), to_date: datetime | None = Query(default=None, alias="to")):
    """Order history. Filter by a restaurant label and/or dates (from and to are inclusive days)."""
    db = get_db()
    query: dict = {"customer_id": user["_id"]}
    if restaurant:
        query["items.restaurant_name"] = restaurant
    if from_date or to_date:
        query["created_at"] = {}
        if from_date:
            query["created_at"]["$gte"] = from_date.replace(tzinfo=None)
        if to_date:
            query["created_at"]["$lt"] = to_date.replace(tzinfo=None) + timedelta(days=1)
    orders = await db.orders.find(query).sort("created_at", -1).limit(100).to_list(100)
    labels = sorted(await db.orders.distinct("items.restaurant_name", {"customer_id": user["_id"]}))
    return {"active": [order_summary(o) for o in orders if o["status"] in ACTIVE],
            "past": [order_summary(o) for o in orders if o["status"] not in ACTIVE], "restaurants": labels}


@customer_app.get("/orders/{order_id}")
async def my_order(order_id: str, user: dict = Customer):
    db = get_db()
    order = await db.orders.find_one({"_id": oid(order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    result = document({k: v for k, v in order.items() if k not in ("client_key", "quoted_earnings_paise", "quoted_rates", "tracking_token_hash")})
    result["can_cancel"] = order["status"] == "placed"
    if order["status"] in ACTIVE:
        # Expected arrival: the scheduled time, or kitchen time (as set on accept) plus the ride.
        start = order.get("scheduled_for") or finished_at(order, "accepted") or order["created_at"]
        km = km_between(order["pickup_address"]["location"]["coordinates"], order["address"]["location"]["coordinates"])
        low, high = eta_range(km, order.get("prep_time_min"))
        result["arrive_between"] = [document(start + timedelta(minutes=0 if order.get("scheduled_for") else low)),
                                    document(start + timedelta(minutes=15 if order.get("scheduled_for") else high))]
    result["can_review_food"] = order["status"] == "delivered" and "food_review" not in order
    result["can_review_partner"] = order["status"] == "delivered" and bool(order.get("partner_id")) and "partner_review" not in order
    ended = finished_at(order, order["status"]) if order["status"] in ("delivered", "cancelled") else None
    result["dispute_open_until"] = (ended + timedelta(days=30)).isoformat() if ended else None
    delivered = next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == "delivered"), None)
    result["complaint_open_until"] = (delivered + timedelta(hours=2)).isoformat() if delivered else None
    # The partner's name and phone are shown only while the order is on its way.
    if order["status"] == "picked_up" and order.get("partner_id"):
        partner = await db.users.find_one({"_id": order["partner_id"]}, {"name": 1, "phone": 1})
        result["partner"] = {"name": (partner or {}).get("name"), "phone": (partner or {}).get("phone")}
        # Ignore unrelated tracking messages and earlier verification codes.
        # The active hash must match the simulated message shown to the owner.
        messages = await db.fake_outbox.find(
            {"order_id": order["_id"], "channel": "sms", "subject": "Delivery code", "encrypted": True},
        ).sort([("created_at", -1), ("_id", -1)]).limit(20).to_list(20)
        current_hash = order.get("delivery_otp_hash")
        for message in messages:
            body = reveal_text(message["body"])
            match = re.search(r"\bis (\d{6})\.", body)
            if current_hash and match and hmac.compare_digest(
                hashlib.sha256(match.group(1).encode()).hexdigest(), current_hash
            ):
                result["delivery_message"] = body
                break
    result["complaints"] = document(await db.complaints.find({"order_id": order["_id"], "raised_by": user["_id"]},
                                                             {"ticket_no": 1, "status": 1, "type": 1, "decision": 1, "photo_file_ids": 1}).to_list(20))
    return result


class CancelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="Changed my mind", min_length=1, max_length=300)


@customer_app.post("/orders/{order_id}/cancel")
async def cancel_my_order(order_id: str, payload: CancelInput = CancelInput(), user: dict = Customer):
    """Customers may cancel until the kitchen accepts. A wallet payment goes straight back to the wallet."""
    db, target = get_db(), oid(order_id)

    async def work(session):
        order = await db.orders.find_one({"_id": target, "customer_id": user["_id"]}, session=session)
        if not order:
            raise HTTPException(404, "Order not found.")
        if order["status"] == "cancelled" and order.get("cancelled_by") in ("customer", "timeout"):
            return {"status": "cancelled", "refund_paise": order.get("refund_paise", 0), "replayed": True}
        if order["status"] != "placed":
            raise HTTPException(409, "The kitchen has already accepted this order, so it can't be cancelled here. Use Help.")
        paid, refunded = await order_money(db, session, order)
        refund = paid - refunded if order["payment"]["method"] == "wallet" else 0
        now = utcnow()
        changed = await db.orders.update_one(
            {"_id": target, "status": "placed"},
            {"$set": {"status": "cancelled", "cancelled_by": "customer", "cancel_reason": payload.reason.strip(),
                      "refund_paise": refunded + refund, "payment.status": "refunded" if refund else "cancelled", "updated_at": now},
             "$push": {"status_history": {"status": "cancelled", "at": now, "by_user_id": user["_id"], "event": "Cancelled by you"}}},
            session=session)
        if not changed.modified_count:
            raise HTTPException(409, "The order changed. Refresh and try again.")
        if refund:
            balance = await balance_change(db, session, user["_id"], refund)
            await db.wallet_transactions.insert_one(new_doc(
                user_id=user["_id"], type="credit", amount_paise=refund, reason="refund", order_id=target,
                balance_after_paise=balance, idempotency_key=f"customer-cancel:{target}", note="Order cancelled by customer"),
                session=session)
        await db.notifications.insert_one(new_doc(user_id=user["_id"], type="order_status", title="Order cancelled",
                                                  body=f"Order {order['order_no']} was cancelled." + (" Your wallet was refunded." if refund else ""),
                                                  order_id=target, read=False), session=session)
        return {"status": "cancelled", "refund_paise": refund, "replayed": False}

    return await atomic(work)


# ---------- wallet and notifications ----------

@customer_app.get("/wallet")
async def my_wallet(user: dict = Customer):
    entries = await get_db().wallet_transactions.find({"user_id": user["_id"]}, {"idempotency_key": 0, "by_admin_id": 0}) \
        .sort("created_at", -1).limit(50).to_list(50)
    return {"balance_paise": int(user.get("wallet_balance_paise", 0)), "transactions": document(entries)}


@customer_app.get("/notifications")
async def my_notifications(user: dict = Customer):
    items = await get_db().notifications.find({"user_id": user["_id"]}).sort("created_at", -1).limit(50).to_list(50)
    return {"unread": sum(1 for n in items if not n.get("read")), "items": document(items)}


@customer_app.post("/notifications/read")
async def read_notifications(user: dict = Customer):
    await get_db().notifications.update_many({"user_id": user["_id"], "read": False}, {"$set": {"read": True, "updated_at": utcnow()}})
    return {"unread": 0}


# ---------- help: complaints ----------

class ComplaintInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: str
    type: Literal["missing_item", "wrong_item", "quality", "late", "partner_conduct", "payment", "other"]
    description: str = Field(min_length=10, max_length=1000)


def finished_at(order: dict, status: str):
    return next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == status), None)


@customer_app.post("/complaints", status_code=201)
async def raise_complaint(payload: ComplaintInput, user: dict = Customer):
    """Food and delivery problems: within the configured window. Payment disputes: within 30 days."""
    db = get_db()
    order = await db.orders.find_one({"_id": oid(payload.order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    now = utcnow().replace(tzinfo=None)
    if payload.type == "payment":
        ended = finished_at(order, order["status"]) if order["status"] in ("delivered", "cancelled") else None
        if not ended:
            raise HTTPException(409, "You can dispute a payment once the order is delivered or cancelled.")
        if now - ended.replace(tzinfo=None) > timedelta(days=30):
            raise HTTPException(409, "Payment disputes must be raised within 30 days.")
    elif order["status"] in ACTIVE:
        # While the order is on its way, only "it's late" or "something else" makes sense.
        if payload.type not in ("late", "other"):
            raise HTTPException(409, "While your order is on its way you can report a delay or something else.")
    else:
        delivered = finished_at(order, "delivered")
        if order["status"] != "delivered" or not delivered:
            raise HTTPException(409, "You can report a problem after the order is delivered.")
        config = await db.settings.find_one({"_id": "platform"}) or {}
        window_hours = int(config.get("complaint_window_hrs", 2))
        if now - delivered.replace(tzinfo=None) > timedelta(hours=window_hours):
            raise HTTPException(409, f"Problems must be reported within {window_hours} hours of delivery. For a payment issue, choose Payment.")
    if await db.complaints.find_one({"order_id": order["_id"], "raised_by": user["_id"], "status": "open"}):
        raise HTTPException(409, "You already have an open report for this order.")
    complaint = new_doc(ticket_no=f"HELP-{utcnow():%y%m%d}-{secrets.token_hex(3).upper()}", order_id=order["_id"],
                        raised_by=user["_id"], raised_by_role="customer", type=payload.type,
                        description=payload.description.strip(), photo_file_ids=[], status="open")
    complaint["_id"] = (await db.complaints.insert_one(complaint)).inserted_id
    return document(complaint)


@customer_app.post("/complaints/{complaint_id}/photos", status_code=201)
async def add_complaint_photo(complaint_id: str, file: UploadFile = File(...), user: dict = Customer):
    """Attach up to 3 photos (PNG or JPEG, 5 MB each) to your own open report. Only the admin can view them."""
    db = get_db()
    complaint = await db.complaints.find_one({"_id": oid(complaint_id), "raised_by": user["_id"], "status": "open"})
    if not complaint:
        raise HTTPException(404, "Open report not found.")
    if len(complaint.get("photo_file_ids", [])) >= 3:
        raise HTTPException(409, "You can add up to 3 photos.")
    raw = await file.read(5 * 1024 * 1024 + 1)
    if not raw or len(raw) > 5 * 1024 * 1024:
        raise HTTPException(413, "Choose an image up to 5 MB.")
    # Trust the file's first bytes, not its name or the browser's label.
    mime = "image/png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if raw.startswith(b"\xff\xd8\xff") else None
    if not mime:
        raise HTTPException(415, "Choose a PNG or JPEG photo.")
    metadata = {"kind": "complaint_photo", "owner_id": user["_id"], "private": True}
    filename = f"complaint-{secrets.token_hex(12)}.{'png' if mime == 'image/png' else 'jpg'}"
    grid_id = await AsyncGridFSBucket(db).upload_from_stream(filename, raw, metadata={**metadata, "contentType": mime})
    file_id = ObjectId()

    async def link(session):
        added = await db.complaints.update_one(
            {"_id": complaint["_id"], "status": "open", "photo_file_ids.2": {"$exists": False}},
            {"$push": {"photo_file_ids": file_id}, "$set": {"updated_at": utcnow()}}, session=session)
        if not added.modified_count:
            raise HTTPException(409, "The report changed or already has 3 photos.")
        await db.files.insert_one(new_doc(_id=file_id, filename=filename, contentType=mime, length=len(raw),
                                          metadata=metadata, gridfs_id=grid_id), session=session)
        return {"photos": len(complaint.get("photo_file_ids", [])) + 1}

    return await atomic(link)


@customer_app.get("/complaints")
async def my_complaints(user: dict = Customer):
    items = await get_db().complaints.find({"raised_by": user["_id"]}).sort("created_at", -1).limit(50).to_list(50)
    return document(items)


# ---------- account: export and deletion request ----------

@customer_app.get("/account/export")
async def export_my_data(user: dict = Customer):
    """Everything we store about the customer, as one JSON download (no passwords or secret hashes)."""
    db, me = get_db(), user["_id"]
    hide = {"client_key": 0, "delivery_otp_hash": 0, "tracking_token_hash": 0}
    return {
        "exported_at": utcnow().isoformat(),
        "profile": {**public_user(user), "addresses": addresses_out(user), "wallet_balance_paise": int(user.get("wallet_balance_paise", 0)),
                    "veg_mode": bool(user.get("veg_mode")), "recent_searches": document(user.get("recent_searches", [])),
                    "favourite_meal_ids": document(user.get("favourite_meal_ids", [])),
                    "saved_recipients": user.get("saved_recipients", []),
                    "created_at": document(user.get("created_at"))},
        "orders": document(await db.orders.find({"customer_id": me}, hide).sort("created_at", -1).to_list(None)),
        "wallet_transactions": document(await db.wallet_transactions.find({"user_id": me}, {"idempotency_key": 0}).to_list(None)),
        "complaints": document(await db.complaints.find({"raised_by": me}).to_list(None)),
        "notifications": document(await db.notifications.find({"user_id": me}).to_list(None)),
        "deletion_requests": document(await db.data_requests.find({"user_id": me}).to_list(None)),
    }


@customer_app.get("/account/deletion")
async def deletion_status(user: dict = Customer):
    request = await get_db().data_requests.find_one({"user_id": user["_id"], "type": "delete"}, sort=[("created_at", -1)])
    return document(request) if request else None


@customer_app.post("/account/deletion", status_code=201)
async def request_deletion(user: dict = Customer):
    """Ask for the account to be deleted. The admin completes it within 30 days (a DPDP-style request)."""
    db = get_db()
    if await db.orders.find_one({"customer_id": user["_id"], "status": {"$in": ACTIVE}}):
        raise HTTPException(409, "Wait until your current order is delivered or cancelled.")
    if await db.data_requests.find_one({"user_id": user["_id"], "type": "delete", "status": {"$in": ["pending", "in_review"]}}):
        raise HTTPException(409, "You already asked for your account to be deleted.")
    request = new_doc(user_id=user["_id"], type="delete", status="pending", due_at=utcnow() + timedelta(days=30))
    request["_id"] = (await db.data_requests.insert_one(request)).inserted_id
    return document(request)


# ---------- reorder and tax invoice ----------

@customer_app.post("/orders/{order_id}/reorder")
async def reorder(order_id: str, user: dict = Customer):
    """Put the meals from a past order back in the cart, with the same choices. Unavailable ones are skipped."""
    db = get_db()
    order = await db.orders.find_one({"_id": oid(order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    owner, added, skipped = {"user_id": user["_id"]}, [], []
    for line in order["items"]:
        dish = await db.menu_items.find_one({"_id": line["menu_item_id"], "in_stock": True, "deleted": {"$ne": True}})
        try:
            if not dish or (dish.get("item_type") == "combo" and not await combo_parts_available(db, dish)):
                raise HTTPException(409, "sold out")
            check_customization(dish, line.get("choices") or {}, line.get("add_ons") or [])
            await put_line_in_cart(db, owner, dish["_id"], line.get("choices") or {}, line.get("add_ons") or [],
                                   line.get("note"), line["qty"])
            added.append(line["name"])
        except HTTPException:
            skipped.append(line["name"])     # sold out, removed, its options changed, or the line is full
    cart = await db.carts.find_one(owner) or {"items": []}
    return {"added": added, "skipped": skipped, "items": document(cart["items"])}


SELLER = {"name": "Bitezy Foods (demo)", "address": "Bitezy kitchen, Hiranandani Gardens, Powai, Mumbai 400076",
          "gstin": "27AAAAA0000A1Z5 (sample, not a real GSTIN)", "fssai": "Sample licence 00000000000000"}


@customer_app.get("/orders/{order_id}/invoice")
async def invoice(order_id: str, user: dict = Customer):
    """Tax invoice data for a delivered order. GST on food is split equally into CGST and SGST (Maharashtra)."""
    order = await get_db().orders.find_one({"_id": oid(order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    if order["status"] != "delivered":
        raise HTTPException(409, "The invoice is ready once the order is delivered.")
    gst = order["bill"]["gst_paise"]
    return {"invoice_no": "INV-" + order["order_no"], "order_no": order["order_no"],
            "date": document(finished_at(order, "delivered")), "seller": SELLER,
            "customer": {"name": user.get("name"), "phone": user.get("phone"), "email": user.get("email")},
            "deliver_to": document(order["address"]),
            "items": [{"name": i["name"], "qty": i["qty"], "unit_price_paise": i["price_paise"],
                       "amount_paise": i["line_total_paise"], "extras": [*(i.get("choices") or {}).values(), *(i.get("add_ons") or [])]}
                      for i in order["items"]],
            "bill": order["bill"], "cgst_paise": gst // 2, "sgst_paise": gst - gst // 2, "tip_paise": order.get("tip_paise", 0),
            "payment_method": order["payment"]["method"],
            "note": "Demo invoice for a learning project. Not valid for tax purposes."}


# ---------- preferences, recent searches, favourites, saved recipients ----------

class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    veg_mode: bool


@customer_app.get("/preferences")
async def my_preferences(user: dict = Customer):
    return {"veg_mode": bool(user.get("veg_mode"))}


@customer_app.patch("/preferences")
async def save_preferences(payload: Preferences, user: dict = Customer):
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"veg_mode": payload.veg_mode, "updated_at": utcnow()}})
    return {"veg_mode": payload.veg_mode}


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    q: str = Field(min_length=2, max_length=100)


@customer_app.get("/searches")
async def recent_searches(user: dict = Customer):
    return [s["q"] for s in user.get("recent_searches", [])]


@customer_app.post("/searches")
async def save_search(payload: SearchInput, user: dict = Customer):
    """Keep the 5 latest distinct searches. A repeat (any letter case) moves to the top."""
    text = " ".join(payload.q.split())
    kept = [s for s in user.get("recent_searches", []) if s["q"].lower() != text.lower()]
    latest = ([{"q": text, "at": utcnow()}] + kept)[:5]
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"recent_searches": latest, "updated_at": utcnow()}})
    return [s["q"] for s in latest]


@customer_app.delete("/searches")
async def clear_searches(user: dict = Customer):
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"recent_searches": [], "updated_at": utcnow()}})
    return []


@customer_app.get("/favourites")
async def my_favourites(user: dict = Customer):
    ids = user.get("favourite_meal_ids", [])
    meals = await get_db().menu_items.find({"_id": {"$in": ids}, "deleted": {"$ne": True}}).to_list(None)
    order = {meal_id: i for i, meal_id in enumerate(ids)}
    return document(sorted(meals, key=lambda m: order.get(m["_id"], 0)))


@customer_app.put("/favourites/{meal_id}")
async def add_favourite(meal_id: str, user: dict = Customer):
    db, target = get_db(), oid(meal_id)
    if not await db.menu_items.find_one({"_id": target, "deleted": {"$ne": True}}, {"_id": 1}):
        raise HTTPException(404, "Meal not found.")
    updated = await db.users.find_one_and_update(
        {"_id": user["_id"], "$or": [{"favourite_meal_ids": target}, {"favourite_meal_ids.99": {"$exists": False}}]},
        {"$addToSet": {"favourite_meal_ids": target}, "$set": {"updated_at": utcnow()}}, return_document=True)
    if not updated:
        raise HTTPException(409, "You can save up to 100 favourite meals.")
    return [str(i) for i in updated["favourite_meal_ids"]]


@customer_app.delete("/favourites/{meal_id}")
async def remove_favourite(meal_id: str, user: dict = Customer):
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"]}, {"$pull": {"favourite_meal_ids": oid(meal_id)}, "$set": {"updated_at": utcnow()}}, return_document=True)
    return [str(i) for i in updated.get("favourite_meal_ids", [])]


@customer_app.get("/recipients")
async def saved_recipients(user: dict = Customer):
    return user.get("saved_recipients", [])


@customer_app.delete("/recipients/{phone}")
async def forget_recipient(phone: str, user: dict = Customer):
    try:
        phone = indian_mobile(phone)
    except ValueError as problem:
        raise HTTPException(422, str(problem))
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"]}, {"$pull": {"saved_recipients": {"phone": phone}}}, return_document=True)
    return updated.get("saved_recipients", [])


# ---------- account linking: verified mobile and email on one account ----------
# The pending code or link lives on the customer's own user record, so the shared otp_codes rule
# (purpose "mobile_login" only) stays unchanged. Codes and links are stored only as hashes.

LINK_ATTEMPTS, LINK_BLOCK = 5, timedelta(minutes=15)


def link_hash(*parts: str) -> str:
    return hmac.digest(settings.otp_secret.encode(), "|".join(parts).encode(), "sha256").hex()


def send_allowed(pending: dict | None, now: datetime) -> None:
    """30 seconds between sends, at most 5 sends an hour, and no sending while blocked."""
    if not pending:
        return
    if pending.get("blocked_until") and pending["blocked_until"] > now:
        raise HTTPException(429, "Too many wrong tries. Try again in 15 minutes.")
    sends = [t for t in pending.get("sends", []) if t > now - timedelta(hours=1)]
    if sends and sends[-1] > now - timedelta(seconds=30):
        raise HTTPException(429, "Wait 30 seconds before asking for another code.")
    if len(sends) >= 5:
        raise HTTPException(429, "Too many codes this hour. Try again later.")


class PhoneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str
    current_password: str | None = Field(default=None, max_length=72)   # needed to replace a verified number

    @field_validator("phone")
    @classmethod
    def phone_ok(cls, value: str) -> str:
        return indian_mobile(value)


class CodeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^[0-9]{6}$")


@customer_app.post("/account/phone")
async def start_phone_link(payload: PhoneInput, user: dict = Customer):
    """Send a 6-digit code to the mobile number the customer wants on their account."""
    if user.get("phone") == payload.phone and user.get("phone_verified_at"):
        raise HTTPException(409, "This number is already verified on your account.")
    if user.get("phone_verified_at"):
        await confirm_password(user, payload.current_password)   # replacing a number: prove it's really you
    db, now = get_db(), utcnow().replace(tzinfo=None)
    pending = user.get("pending_phone") or {}
    send_allowed(pending, now)
    code = f"{secrets.randbelow(1000000):06d}"
    keep = [t for t in pending.get("sends", []) if t > now - timedelta(hours=1)] if pending.get("phone") == payload.phone else []
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"pending_phone": {
        "phone": payload.phone, "code_hash": link_hash("phone", str(user["_id"]), payload.phone, code),
        "expires_at": now + timedelta(minutes=5), "attempts": 0, "sends": keep + [now]}, "updated_at": now}})
    # Whether the number belongs to someone else is only revealed after the code proves ownership.
    await write_fake_message("sms", payload.phone, "Verify mobile", f"Your Bitezy code to add this number is {code}. It expires in 5 minutes.",
                             user_id=user["_id"])
    return {"phone": payload.phone, "expires_in": 300, "resend_after": 30}


@customer_app.post("/account/phone/verify")
async def finish_phone_link(payload: CodeInput, user: dict = Customer):
    db, now = get_db(), utcnow().replace(tzinfo=None)
    pending = user.get("pending_phone")
    if not pending or pending["expires_at"] <= now:
        raise HTTPException(410, "The code expired. Ask for a new one.")
    if pending.get("blocked_until") and pending["blocked_until"] > now:
        raise HTTPException(429, "Too many wrong tries. Try again in 15 minutes.")
    if not hmac.compare_digest(pending["code_hash"], link_hash("phone", str(user["_id"]), pending["phone"], payload.code)):
        attempts = pending.get("attempts", 0) + 1
        change = {"pending_phone.attempts": attempts}
        if attempts >= LINK_ATTEMPTS:
            change.update({"pending_phone.blocked_until": now + LINK_BLOCK, "pending_phone.expires_at": now})
        await db.users.update_one({"_id": user["_id"]}, {"$set": change})
        if attempts >= LINK_ATTEMPTS:
            raise HTTPException(429, "Too many wrong tries. Try again in 15 minutes.")
        raise HTTPException(400, f"Incorrect code. {LINK_ATTEMPTS - attempts} tries left.")
    try:
        updated = await db.users.find_one_and_update(
            {"_id": user["_id"], "pending_phone.code_hash": pending["code_hash"]},
            {"$set": {"phone": pending["phone"], "phone_verified_at": now, "updated_at": now}, "$unset": {"pending_phone": ""}},
            return_document=True)
    except DuplicateKeyError:
        # Accounts are never merged automatically; the number stays with the account that has it.
        await db.users.update_one({"_id": user["_id"]}, {"$unset": {"pending_phone": ""}})
        raise HTTPException(409, "This number is linked to another Bitezy account, so it can't be added here.")
    if not updated:
        raise HTTPException(409, "The code was already used. Ask for a new one.")
    return {"user": public_user(updated)}


class EmailLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str | None = Field(default=None, max_length=72)   # new password, when the account has none yet
    current_password: str | None = Field(default=None, max_length=72)   # needed to replace an email


async def confirm_password(user: dict, given: str | None) -> None:
    """Changing a verified contact needs the current password, when the account has one."""
    if user.get("password_hash") and not (given and await run_in_threadpool(verify_password, given, user["password_hash"])):
        raise HTTPException(403, "Enter your current password to change this.")


class TokenInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=200)


@customer_app.post("/account/email")
async def start_email_link(payload: EmailLinkInput, user: dict = Customer):
    """Send a one-time verification link to the email the customer wants on their account."""
    if user.get("email") and str(payload.email).lower() == user["email"]:
        raise HTTPException(409, "This email is already on your account.")
    if user.get("email"):
        await confirm_password(user, payload.current_password)
    if not (user.get("name") or "").strip():
        raise HTTPException(422, "Add your name first.")
    db, now = get_db(), utcnow().replace(tzinfo=None)
    pending = user.get("pending_email") or {}
    send_allowed(pending, now)
    hashed = user.get("password_hash")
    if not hashed:
        if not payload.password:
            raise HTTPException(422, "Choose a password so you can also sign in with your email.")
        hashed = await password_hash(payload.password)
    email, token = str(payload.email).lower(), secrets.token_urlsafe(32)
    keep = [t for t in pending.get("sends", []) if t > now - timedelta(hours=1)]
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"pending_email": {
        "email": email, "token_hash": link_hash("email", str(user["_id"]), email, token), "password_hash": hashed,
        "expires_at": now + timedelta(hours=24), "sends": keep + [now]}, "updated_at": now}})
    await db.fake_outbox.insert_one(new_doc(channel="email", to=email, body=protect_text(token), encrypted=True,
                                            action="link_email", user_id=user["_id"], delete_at=now + timedelta(hours=24)))
    return {"email": email, "expires_in": 86400}


@customer_app.post("/account/email/verify")
async def finish_email_link(payload: TokenInput, user: dict = Customer):
    db, now = get_db(), utcnow().replace(tzinfo=None)
    pending = user.get("pending_email")
    if not pending or pending["expires_at"] <= now or not hmac.compare_digest(
            pending["token_hash"], link_hash("email", str(user["_id"]), pending["email"], payload.token)):
        raise HTTPException(400, "This link is invalid or expired. Ask for a new one.")
    try:
        updated = await db.users.find_one_and_update(
            {"_id": user["_id"], "pending_email.token_hash": pending["token_hash"]},
            {"$set": {"email": pending["email"], "email_verified_at": now, "password_hash": pending["password_hash"], "updated_at": now},
             "$unset": {"pending_email": ""}}, return_document=True)
    except DuplicateKeyError:
        await db.users.update_one({"_id": user["_id"]}, {"$unset": {"pending_email": ""}})
        raise HTTPException(409, "This email is linked to another Bitezy account, so it can't be added here.")
    if not updated:
        raise HTTPException(409, "This link was already used.")
    return {"user": public_user(updated)}


@customer_app.get("/account/contact-status")
async def contact_status(user: dict = Customer):
    now = utcnow().replace(tzinfo=None)
    phone, email = user.get("pending_phone"), user.get("pending_email")
    return {"phone": user.get("phone"), "phone_verified": bool(user.get("phone_verified_at")),
            "email": user.get("email"), "has_password": bool(user.get("password_hash")),
            "pending_phone": phone["phone"] if phone and phone["expires_at"] > now else None,
            "pending_email": email["email"] if email and email["expires_at"] > now else None}


@customer_app.get("/account/demo-inbox")
async def account_demo_inbox(request: Request, user: dict = Customer):
    """Local demo only: the simulated text or email sent for adding a contact. Never real messages."""
    if not demo_allowed(request):
        raise HTTPException(404, "Demo inbox unavailable.")
    db, now, out = get_db(), utcnow().replace(tzinfo=None), []
    phone, email = user.get("pending_phone"), user.get("pending_email")
    if phone and phone["expires_at"] > now:
        sms = await db.fake_outbox.find_one({"user_id": user["_id"], "subject": "Verify mobile", "to": phone["phone"]},
                                            sort=[("created_at", -1)])
        if sms:
            out.append({"channel": "sms", "to": "•••• " + phone["phone"][-4:], "body": reveal_text(sms["body"])})
    if email and email["expires_at"] > now:
        mail = await db.fake_outbox.find_one({"user_id": user["_id"], "action": "link_email", "to": email["email"]},
                                             sort=[("created_at", -1)])
        if mail:
            out.append({"channel": "email", "to": email["email"], "body": "Confirm this email for your Bitezy account.",
                        "token": reveal_text(mail["body"])})
    return out


# ---------- public tracking page for a gift recipient ----------

tracking = APIRouter(prefix="/track", route_class=EnvelopeRoute)


@tracking.get("/{token}")
async def track_order(token: str):
    """What the person receiving a gift may see: progress, what's coming and the message.
    No customer details, no address, and no prices when the sender hid them."""
    if not 20 <= len(token) <= 64:
        raise HTTPException(404, "Tracking link not found.")
    order = await get_db().orders.find_one({"tracking_token_hash": hashlib.sha256(token.encode()).hexdigest()})
    if not order:
        raise HTTPException(404, "Tracking link not found.")
    hide = order.get("hide_prices", False)
    view = {"order_no": order["order_no"], "status": order["status"], "recipient_name": (order.get("recipient") or {}).get("name"),
            "gift_message": order.get("gift_message") or "", "scheduled_for": document(order.get("scheduled_for")),
            "timeline": [{"status": h["status"], "at": document(h["at"])} for h in order.get("status_history", [])
                         if h.get("event") != "claimed"],
            "items": [{"name": i["name"], "qty": i["qty"], **({} if hide else {"price_paise": i["line_total_paise"]})} for i in order["items"]],
            "prices_hidden": hide}
    if not hide:
        view["total_paise"] = order["bill"]["total_paise"] + order.get("tip_paise", 0)
        view["to_collect_paise"] = order["payment"]["to_collect_paise"]
    return view

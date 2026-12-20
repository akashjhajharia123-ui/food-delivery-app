"""Customer account, checkout and order routes.

Uses the shared collections and order statuses exactly as they are (placed → accepted → preparing →
ready → picked_up → delivered, or cancelled). Admin and partner routes live elsewhere.
"""
import math
import secrets
from datetime import timedelta
from typing import Literal
from uuid import UUID

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.admin_operations import atomic, balance_change, order_money
from app.core.deps import public_user, require_role
from app.core.responses import EnvelopeRoute
from app.core.secure_fields import reveal_text
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import check_customization, combo_parts_available, new_doc, oid, utcnow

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


async def pickup_point() -> dict:
    config = await get_db().settings.find_one({"_id": "platform"})
    if not config or not config.get("default_pickup_address"):
        raise HTTPException(409, "The pickup point is not set up yet.")
    return config


async def address_doc(payload: AddressInput) -> dict:
    config = await pickup_point()
    point = [payload.longitude, payload.latitude]
    if km_between(point, config["default_pickup_address"]["location"]["coordinates"]) > SERVICE_RADIUS_KM:
        raise HTTPException(422, f"We deliver within {SERVICE_RADIUS_KM} km of our kitchen in Powai.")
    return {"label": payload.label.strip(), "line": payload.line.strip(), "landmark": payload.landmark.strip(),
            "location": {"type": "Point", "coordinates": point}}


def addresses_out(user: dict) -> list:
    # The first saved address is the default one.
    return [{**document(a), "is_default": i == 0} for i, a in enumerate(user.get("addresses", []))]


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

class CheckoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address_id: str
    payment_method: Literal["cod", "wallet"]
    tip_paise: int = Field(default=0, ge=0, le=50000)
    instructions: str = Field(default="", max_length=300)
    no_cutlery: bool = False


class PlaceOrderInput(CheckoutInput):
    expected_total_paise: int = Field(ge=0)   # what the customer saw; a different server total means prices changed


async def build_checkout(user: dict, payload: CheckoutInput, session=None) -> dict:
    """Work out the real bill from the cart and current menu. The browser never sends prices."""
    db = get_db()
    cart = await db.carts.find_one({"user_id": user["_id"]}, session=session)
    if not cart or not cart.get("items"):
        raise HTTPException(400, "Your cart is empty.")
    address = next((a for a in user.get("addresses", []) if str(a.get("_id")) == payload.address_id), None)
    if not address:
        raise HTTPException(404, "Choose a saved delivery address.")
    config = await pickup_point()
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
            "wallet_enough": balance >= payable}


def checkout_out(data: dict) -> dict:
    return document({k: v for k, v in data.items() if k != "cart"})


@customer_app.post("/checkout/preview")
async def checkout_preview(payload: CheckoutInput, user: dict = Customer):
    return checkout_out(await build_checkout(user, payload))


@customer_app.post("/orders", status_code=201)
async def place_order(payload: PlaceOrderInput, user: dict = Customer,
                      idempotency_key: UUID = Header(alias="Idempotency-Key")):
    """Place the order in one transaction: check prices, take the wallet payment, save the order, empty the cart."""
    if not (user.get("name") or "").strip():
        raise HTTPException(422, "Add your name in Account before ordering.")
    db, key = get_db(), str(idempotency_key)

    async def work(session):
        # Same key again (a retry after a slow network): return the order we already made.
        earlier = await db.orders.find_one({"customer_id": user["_id"], "client_key": key}, session=session)
        if earlier:
            return {"order": document(earlier), "replayed": True}
        fresh = await db.users.find_one({"_id": user["_id"]}, session=session)
        data = await build_checkout(fresh, payload, session)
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
        order = new_doc(
            _id=order_id, order_no=order_no, customer_id=user["_id"], partner_id=None, client_key=key,
            items=data["items"], bill=data["bill"], tip_paise=data["tip_paise"],
            payment={"method": payload.payment_method, "wallet_used_paise": data["payable_paise"] if wallet else 0,
                     "to_collect_paise": 0 if wallet else data["payable_paise"], "status": "paid" if wallet else "pending"},
            pickup_address=(await pickup_point())["default_pickup_address"],
            address={k: data["address"][k] for k in ("label", "line", "landmark", "location") if k in data["address"]},
            instructions=payload.instructions.strip(), no_cutlery=payload.no_cutlery, status="placed",
            status_history=[{"status": "placed", "at": now, "by_user_id": user["_id"], "event": "Order placed"}])
        await db.orders.insert_one(order, session=session)
        # Deleting the exact cart we priced makes a second, simultaneous order attempt fail.
        removed = await db.carts.delete_one({"_id": data["cart"]["_id"], "items": data["cart"]["items"]}, session=session)
        if not removed.deleted_count:
            raise HTTPException(409, "Your cart changed. Check it and try again.")
        await db.notifications.insert_one(new_doc(user_id=user["_id"], type="order_status", title="Order placed",
                                                  body=f"Order {order_no} is waiting for the kitchen to accept it.",
                                                  order_id=order_id, link=f"/orders/{order_id}", read=False), session=session)
        return {"order": document(order), "replayed": False}

    return await atomic(work)


# ---------- orders ----------

def order_summary(order: dict) -> dict:
    return {"_id": str(order["_id"]), "order_no": order["order_no"], "status": order["status"],
            "created_at": order["created_at"].isoformat(), "total_paise": order["bill"]["total_paise"] + order.get("tip_paise", 0),
            "items": [f"{i['qty']} × {i['name']}" for i in order["items"]], "payment_method": order["payment"]["method"]}


@customer_app.get("/orders")
async def my_orders(user: dict = Customer):
    orders = await get_db().orders.find({"customer_id": user["_id"]}).sort("created_at", -1).limit(100).to_list(100)
    return {"active": [order_summary(o) for o in orders if o["status"] in ACTIVE],
            "past": [order_summary(o) for o in orders if o["status"] not in ACTIVE]}


@customer_app.get("/orders/{order_id}")
async def my_order(order_id: str, user: dict = Customer):
    db = get_db()
    order = await db.orders.find_one({"_id": oid(order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    result = document({k: v for k, v in order.items() if k not in ("client_key", "quoted_earnings_paise", "quoted_rates")})
    result["can_cancel"] = order["status"] == "placed"
    delivered = next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == "delivered"), None)
    result["complaint_open_until"] = (delivered + timedelta(hours=2)).isoformat() if delivered else None
    # The partner's name and phone are shown only while the order is on its way.
    if order["status"] == "picked_up" and order.get("partner_id"):
        partner = await db.users.find_one({"_id": order["partner_id"]}, {"name": 1, "phone": 1})
        result["partner"] = {"name": (partner or {}).get("name"), "phone": (partner or {}).get("phone")}
        message = await db.fake_outbox.find_one({"order_id": order["_id"], "channel": "sms"}, sort=[("created_at", -1)])
        if message and message.get("encrypted"):
            result["delivery_message"] = reveal_text(message["body"])
    result["complaints"] = document(await db.complaints.find({"order_id": order["_id"], "raised_by": user["_id"]},
                                                             {"ticket_no": 1, "status": 1, "type": 1, "decision": 1}).to_list(20))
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
        if order["status"] == "cancelled" and order.get("cancelled_by") == "customer":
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
    type: Literal["missing_item", "wrong_item", "quality", "late", "partner_conduct", "other"]
    description: str = Field(min_length=10, max_length=1000)


@customer_app.post("/complaints", status_code=201)
async def raise_complaint(payload: ComplaintInput, user: dict = Customer):
    db = get_db()
    order = await db.orders.find_one({"_id": oid(payload.order_id), "customer_id": user["_id"]})
    if not order:
        raise HTTPException(404, "Order not found.")
    delivered = next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == "delivered"), None)
    if order["status"] != "delivered" or not delivered:
        raise HTTPException(409, "You can report a problem after the order is delivered.")
    config = await db.settings.find_one({"_id": "platform"}) or {}
    if utcnow() - delivered.replace(tzinfo=utcnow().tzinfo) > timedelta(hours=int(config.get("complaint_window_hrs", 2))):
        raise HTTPException(409, "Problems must be reported within 2 hours of delivery.")
    if await db.complaints.find_one({"order_id": order["_id"], "raised_by": user["_id"], "status": "open"}):
        raise HTTPException(409, "You already have an open report for this order.")
    complaint = new_doc(ticket_no=f"HELP-{utcnow():%y%m%d}-{secrets.token_hex(3).upper()}", order_id=order["_id"],
                        raised_by=user["_id"], raised_by_role="customer", type=payload.type,
                        description=payload.description.strip(), photo_file_ids=[], status="open")
    complaint["_id"] = (await db.complaints.insert_one(complaint)).inserted_id
    return document(complaint)


@customer_app.get("/complaints")
async def my_complaints(user: dict = Customer):
    items = await get_db().complaints.find({"raised_by": user["_id"]}).sort("created_at", -1).limit(50).to_list(50)
    return document(items)


# ---------- account: export and deletion request ----------

@customer_app.get("/account/export")
async def export_my_data(user: dict = Customer):
    """Everything we store about the customer, as one JSON download (no passwords or secret hashes)."""
    db, me = get_db(), user["_id"]
    hide = {"client_key": 0, "delivery_otp_hash": 0}
    return {
        "exported_at": utcnow().isoformat(),
        "profile": {**public_user(user), "addresses": addresses_out(user), "wallet_balance_paise": int(user.get("wallet_balance_paise", 0)),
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

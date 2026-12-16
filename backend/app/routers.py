import re
import asyncio
import base64
import hashlib
import json
import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from bson import ObjectId
from fastapi import APIRouter, Body, Cookie, Depends, File, HTTPException, Query, Request, Response, UploadFile
from gridfs import AsyncGridFSBucket
from pymongo import ReturnDocument

from app.core.config import settings
from app.core.deps import current_user, public_user, require_role
from app.core.secure_fields import protect_text, reveal_text
from app.core.security import create_token, hash_password, verify_password
from app.core.serialization import document
from app.db import mongo
from app.db.mongo import get_db
from app.schemas import CartItemInput, DealInput, DecisionInput, DeliveryInput, LoginRequest, OrderInput, RegisterRequest, StatusInput

router = APIRouter()
customer = APIRouter(prefix="/customer", dependencies=[Depends(require_role("customer"))])
partner = APIRouter(prefix="/partner", dependencies=[Depends(require_role("partner"))])
admin = APIRouter(prefix="/admin", dependencies=[Depends(require_role("admin"))])


def oid(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise HTTPException(status_code=422, detail="Invalid id")
    return ObjectId(value)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_doc(**values):
    now = utcnow()
    return {"created_at": now, "updated_at": now, **values}


async def record_audit(actor: dict, action: str, target_type: str, target_id, before=None, after=None):
    await get_db().audit_logs.insert_one(new_doc(
        actor_id=actor["_id"], actor_role=actor["role"], action=action,
        target={"type": target_type, "id": target_id}, before=before, after=after,
    ))


async def notify(user_id: ObjectId, title: str, body: str, link: str = ""):
    await get_db().notifications.insert_one(new_doc(user_id=user_id, type="order_status", title=title, body=body, link=link, read=False))


async def write_fake_message(channel: str, recipient: str, subject: str, text: str, **extra):
    # Fake messages are encrypted at rest. The demo inbox decrypts only for the intended recipient.
    await get_db().fake_outbox.insert_one(new_doc(
        channel=channel, to=recipient, subject=subject, body=protect_text(text), encrypted=True, **extra,
    ))


def haversine_m(a: list[float], b: list[float]) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


@router.post("/auth/register", status_code=201)
async def register(payload: RegisterRequest):
    db = get_db()
    email = str(payload.email).lower()
    if await db.users.find_one({"email": email}):
        raise HTTPException(409, "An account with this email already exists")
    status = "pending" if payload.role == "partner" else "active"
    user = new_doc(name=payload.name.strip(), email=email, phone=payload.phone, password_hash=hash_password(payload.password),
                   role=payload.role, status=status, token_version=0, failed_logins=0, wallet_balance_paise=0,
                   addresses=[], recent_searches=[], veg_mode=False)
    if payload.role == "partner":
        user["partner"] = {"vehicle": {}, "documents_file_ids": [], "online": False, "cash_in_hand_paise": 0}
    inserted = await db.users.insert_one(user)
    user["_id"] = inserted.inserted_id
    return {"user": public_user(user), "message": "Partner accounts need admin approval." if status == "pending" else "Account created."}


@router.post("/auth/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    db = get_db()
    email = str(payload.email).lower()
    user = await db.users.find_one({"email": email})
    if not user:
        # Keep response and timing similar for unknown emails.
        hash_password("constant-time-placeholder-password")
        raise HTTPException(401, "Email or password is incorrect")
    now = utcnow()
    if user.get("locked_until") and user["locked_until"] > now:
        raise HTTPException(423, "Too many attempts. Try again in 15 minutes.")
    if not verify_password(payload.password, user["password_hash"]):
        fails = user.get("failed_logins", 0) + 1
        changes = {"failed_logins": fails, "updated_at": now}
        if fails >= 5:
            changes.update({"failed_logins": 0, "locked_until": now + timedelta(minutes=15)})
        await db.users.update_one({"_id": user["_id"]}, {"$set": changes})
        raise HTTPException(401, "Email or password is incorrect")
    if user.get("status") != "active":
        raise HTTPException(403, "This account is pending approval or blocked")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"failed_logins": 0, "locked_until": None, "updated_at": now}})
    response.set_cookie("access_token", create_token(user), httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=settings.jwt_expire_minutes * 60, path="/")
    await record_audit(user, "auth.login", "user", user["_id"], after={"role": user["role"]}) if user["role"] == "admin" else asyncio.sleep(0)

    guest_id = request.cookies.get("guest_id")
    if guest_id and user["role"] == "customer":
        guest = await db.carts.find_one({"guest_id": guest_id})
        if guest:
            existing = await db.carts.find_one({"user_id": user["_id"]})
            items = (existing or {}).get("items", []) + guest.get("items", [])
            await db.carts.update_one({"user_id": user["_id"]}, {"$set": {"items": items, "updated_at": now},
                "$setOnInsert": {"created_at": now}}, upsert=True)
            await db.carts.delete_one({"_id": guest["_id"]})
        response.delete_cookie("guest_id", path="/")
    return {"user": public_user(user)}


@router.post("/auth/logout")
async def logout(response: Response, user: dict = Depends(current_user)):
    if user["role"] == "admin":
        await record_audit(user, "auth.logout", "user", user["_id"])
    response.delete_cookie("access_token", path="/")
    return {"ok": True}


@router.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return {"user": public_user(user)}


@router.post("/auth/forgot-password")
async def forgot_password(payload: dict = Body(...)):
    email = str(payload.get("email", "")).strip().lower()
    user = await get_db().users.find_one({"email": email, "status": "active"})
    # Always return the same response to avoid revealing whether an email is registered.
    if user:
        token = secrets.token_urlsafe(32)
        await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"password_reset": {
            "token_hash": hashlib.sha256(token.encode()).hexdigest(), "expires_at": utcnow() + timedelta(minutes=15)}}})
        await write_fake_message("email", email, "Password reset", f"Use this one-time reset token within 15 minutes: {token}")
    return {"message": "If the account exists, a reset link is in the fake inbox."}


@router.post("/auth/reset-password")
async def reset_password(payload: dict = Body(...)):
    token = str(payload.get("token", ""))
    password = str(payload.get("password", ""))
    if len(password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters")
    result = await get_db().users.update_one(
        {"status": "active", "password_reset.token_hash": hashlib.sha256(token.encode()).hexdigest(),
         "password_reset.expires_at": {"$gt": utcnow()}},
        {"$set": {"password_hash": hash_password(password), "updated_at": utcnow()},
         "$inc": {"token_version": 1}, "$unset": {"password_reset": ""}})
    if not result.matched_count:
        raise HTTPException(400, "Reset link is invalid or expired")
    return {"ok": True}


@router.post("/auth/change-password")
async def change_password(payload: dict = Body(...), response: Response = None, user: dict = Depends(current_user)):
    if not verify_password(str(payload.get("current_password", "")), user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    password = str(payload.get("new_password", ""))
    if len(password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters")
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(password), "updated_at": utcnow()}, "$inc": {"token_version": 1}, "$unset": {"password_reset": ""}})
    if response:
        response.delete_cookie("access_token", path="/")
    return {"ok": True, "message": "Password changed. Sign in again."}


@router.get("/health")
async def health():
    await get_db().command("ping")
    return {"ok": True, "database": settings.db_name}


@customer.get("/home")
async def customer_home(lat: float | None = None, lng: float | None = None):
    db = get_db()
    categories = await db.categories.find({"hidden": {"$ne": True}}).sort("order", 1).to_list(100)
    items = await db.menu_items.find({"in_stock": True, "deleted": {"$ne": True}}).limit(100).to_list(100)
    deals_q = {"status": "live", "ends_at": {"$gt": utcnow()}, "portions_left": {"$gt": 0}}
    if lat is not None and lng is not None:
        deals_q["location"] = {"$near": {"$geometry": {"type": "Point", "coordinates": [lng, lat]}, "$maxDistance": 30000}}
    deals = await db.deals.find(deals_q).limit(20).to_list(20)
    return {"categories": document(categories), "items": document(items), "deals": document(deals)}


@customer.get("/meals")
async def list_meals(category: str | None = None):
    query = {"in_stock": True, "deleted": {"$ne": True}}
    if category:
        query["category_ids"] = oid(category)
    return document(await get_db().menu_items.find(query).sort("name", 1).to_list(None))


@customer.get("/search")
async def search(q: str = Query(min_length=1, max_length=100), user: dict = Depends(current_user)):
    text = q.strip()
    db = get_db()
    category_ids = await db.categories.distinct("_id", {"name": {"$regex": "^" + re.escape(text) + "$", "$options": "i"}})
    query = {"$or": [{"name": {"$regex": re.escape(text), "$options": "i"}}, {"category_ids": {"$in": category_ids}}], "in_stock": True, "deleted": {"$ne": True}}
    items = await db.menu_items.find(query).sort("name", 1).to_list(None)
    await get_db().users.update_one({"_id": user["_id"]}, {"$push": {"recent_searches": {"$each": [{"q": text, "at": utcnow()}], "$position": 0, "$slice": 10}}})
    return {"items": document(items)}


def cart_owner(user: dict | None, guest_id: str | None):
    if user:
        return {"user_id": user["_id"]}
    if guest_id:
        return {"guest_id": guest_id}
    return None


@router.get("/customer/cart")
async def get_cart(response: Response, guest_id: str | None = Cookie(default=None), user: dict | None = Depends(lambda: None)):
    # Guests may browse and keep a cart without an account.
    if user is None:
        if not guest_id:
            guest_id = str(uuid.uuid4())
            response.set_cookie("guest_id", guest_id, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=604800, path="/")
        owner = {"guest_id": guest_id}
    else:
        owner = {"user_id": user["_id"]}
    cart = await get_db().carts.find_one(owner)
    return document(cart) if cart else {"items": [], "restaurant_name": None}


@router.get("/customer/cart/current")
async def cart_current(response: Response, guest_id: str | None = Cookie(default=None), access_token: str | None = Cookie(default=None)):
    user = None
    if access_token:
        try:
            claim = jwt.decode(access_token, settings.jwt_secret, algorithms=["HS256"])
            user = await get_db().users.find_one({"_id": ObjectId(claim["sub"]), "status": "active", "token_version": claim.get("token_version")})
        except Exception:
            user = None
    if user:
        cart = await get_db().carts.find_one({"user_id": user["_id"]})
    else:
        guest_id = guest_id or str(uuid.uuid4())
        response.set_cookie("guest_id", guest_id, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=604800, path="/")
        cart = await get_db().carts.find_one({"guest_id": guest_id})
    return document(cart) if cart else {"items": [], "restaurant_name": None}


@router.post("/customer/cart/items")
async def add_cart_item(payload: CartItemInput, response: Response, guest_id: str | None = Cookie(default=None), access_token: str | None = Cookie(default=None)):
    db = get_db(); user = None
    if access_token:
        try:
            claim = jwt.decode(access_token, settings.jwt_secret, algorithms=["HS256"])
            user = await db.users.find_one({"_id": ObjectId(claim["sub"]), "role": "customer", "status": "active", "token_version": claim.get("token_version")})
        except Exception: user = None
    if user: owner = {"user_id": user["_id"]}
    else:
        guest_id = guest_id or str(uuid.uuid4())
        response.set_cookie("guest_id", guest_id, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=604800, path="/")
        owner = {"guest_id": guest_id}
    item_id = oid(payload.menu_item_id)
    item = await db.menu_items.find_one({"_id": item_id, "in_stock": True, "deleted": {"$ne": True}})
    if not item: raise HTTPException(404, "Dish is unavailable")
    cart = await db.carts.find_one(owner)
    entry = {"menu_item_id": item_id, "qty": payload.qty, "choices": payload.choices, "add_ons": payload.add_ons, "note": payload.note}
    items = cart.get("items", []) if cart else []
    items.append(entry)
    await db.carts.update_one(owner, {"$set": {"items": items, "updated_at": utcnow()}, "$setOnInsert": {"created_at": utcnow()}}, upsert=True)
    return {"ok": True, "items": document(items)}


@router.delete("/customer/cart")
async def clear_cart(guest_id: str | None = Cookie(default=None), access_token: str | None = Cookie(default=None)):
    owner = None
    if access_token:
        try:
            c = jwt.decode(access_token, settings.jwt_secret, algorithms=["HS256"])
            owner = {"user_id": ObjectId(c["sub"])}
        except Exception: pass
    if owner is None and guest_id: owner = {"guest_id": guest_id}
    if owner: await get_db().carts.delete_one(owner)
    return {"ok": True}


@router.post("/customer/checkout/preview")
async def checkout_preview(payload: OrderInput, user: dict = Depends(require_role("customer"))):
    return document(await calculate_bill(user, payload))


async def calculate_bill(user: dict, payload: OrderInput):
    db = get_db()
    cart = await db.carts.find_one({"user_id": user["_id"]})
    if not cart or not cart.get("items"): raise HTTPException(400, "Your cart is empty")
    items, subtotal = [], 0
    for entry in cart["items"]:
        dish = await db.menu_items.find_one({"_id": entry["menu_item_id"], "in_stock": True, "deleted": {"$ne": True}})
        if not dish: raise HTTPException(409, "A dish in your cart is no longer available")
        unit = dish["price_paise"]
        choices = entry.get("choices", {})
        for group in dish.get("option_groups", []):
            selected = choices.get(group["name"])
            choice = next((x for x in group.get("choices", []) if x["name"] == selected), None)
            if group.get("required") and choice is None: raise HTTPException(422, f"Choose {group['name']} for {dish['name']}")
            if choice: unit += int(choice.get("extra_paise", 0))
        for addon_name in entry.get("add_ons", []):
            addon = next((x for x in dish.get("add_ons", []) if x["name"] == addon_name), None)
            if addon is None: raise HTTPException(422, "An add-on is no longer available")
            unit += int(addon.get("extra_paise", 0))
        line = unit * int(entry["qty"]); subtotal += line
        members = [dish]
        if dish.get("item_type") == "combo":
            parts = await db.menu_items.find({"_id": {"$in": dish["item_ids"]}, "in_stock": True, "deleted": {"$ne": True}, "item_type":{"$ne":"combo"}}).to_list(None)
            by_id = {part["_id"]: part for part in parts}
            if any(i not in by_id for i in dish["item_ids"]):
                raise HTTPException(409, "A meal in this combo is unavailable")
            members = [by_id[i] for i in dish["item_ids"]]
        meals = [{"menu_item_id": part["_id"], "name": part["name"], "restaurant_name": part["restaurant_name"]} for part in members]
        items.append({**entry, "meals": meals, "restaurant_name": dish["restaurant_name"], "name": dish["name"], "food_type": dish["food_type"], "price_paise": unit, "line_total_paise": line})
    cfg = await db.settings.find_one({"_id": "platform"}) or {"fees": {"delivery_per_km_paise": 800, "min_delivery_paise": 2000, "platform_paise": 500}, "gst_pct": 5}
    fees = cfg.get("fees", {})
    packaging = 0; delivery = int(fees.get("min_delivery_paise", 2000)); platform_fee = int(fees.get("platform_paise", 500))
    gst = round((subtotal + packaging) * float(cfg.get("gst_pct", 5)) / 100)
    discount = 0
    coupon_code = payload.coupon_code or cart.get("coupon_code")
    if coupon_code:
        coupon = await db.coupons.find_one({"code": coupon_code.upper(), "active": True, "expires_at": {"$gt": utcnow()}})
        if not coupon: raise HTTPException(400, "Coupon is invalid or expired")
        if subtotal < coupon.get("min_order_paise", 0): raise HTTPException(400, "Order does not meet the coupon minimum")
        discount = int(coupon.get("value", 0)) if coupon["type"] == "flat" else subtotal * int(coupon.get("value", 0)) // 100
        discount = min(discount, coupon.get("max_discount_paise", discount))
        discount = min(discount, subtotal)
    total = subtotal + packaging + delivery + platform_fee + gst - discount
    if payload.payment_method == "wallet" and payload.wallet_used_paise == 0:
        wallet_used = total + payload.tip_paise
    else: wallet_used = payload.wallet_used_paise
    if wallet_used > user.get("wallet_balance_paise", 0): raise HTTPException(400, "Wallet balance is too low")
    if payload.payment_method == "cod" and wallet_used > 0 and wallet_used >= total + payload.tip_paise:
        raise HTTPException(422, "Use wallet payment for a fully wallet-paid order")
    bill = {"items_paise": subtotal, "packaging_paise": packaging, "delivery_fee_paise": delivery,
            "platform_fee_paise": platform_fee, "gst_paise": gst, "discount_paise": discount, "total_paise": total}
    return {"items": items, "bill": bill, "tip_paise": payload.tip_paise, "wallet_used_paise": wallet_used,
            "to_collect_paise": max(0, total + payload.tip_paise - wallet_used), "payment_method": payload.payment_method,
            "coupon_code": coupon_code}


@router.post("/customer/orders", status_code=201)
async def place_order(payload: OrderInput, user: dict = Depends(require_role("customer"))):
    db = get_db(); billdata = await calculate_bill(user, payload); now = utcnow()
    if payload.address_id:
        address = next((a for a in user.get("addresses", []) if str(a.get("_id")) == payload.address_id), None)
        if not address: raise HTTPException(404, "Saved address not found")
    elif payload.address:
        address = payload.address
    else: raise HTTPException(422, "Choose a delivery address")
    order_no = f"FD-{now:%Y%m%d}-{secrets.token_hex(3).upper()}"
    pickup_otp = f"{secrets.randbelow(1000000):06d}"
    config = await db.settings.find_one({"_id": "platform"})
    if not config or not config.get("default_pickup_address"):
        raise HTTPException(409, "Configure the pickup address before placing an order")
    order = new_doc(_id=ObjectId(), pickup_address=config["default_pickup_address"], order_no=order_no, customer_id=user["_id"], partner_id=None,
        items=billdata["items"], bill=billdata["bill"], coupon_code=billdata["coupon_code"], tip_paise=payload.tip_paise,
        payment={"method": payload.payment_method, "wallet_used_paise": billdata["wallet_used_paise"], "to_collect_paise": billdata["to_collect_paise"], "status": "pending"},
        address={k: address.get(k) for k in ["label", "line", "landmark", "location"] if k in address},
        instructions=payload.instructions or "", no_cutlery=payload.no_cutlery, status="placed",
        status_history=[{"status": "placed", "at": now, "by_user_id": user["_id"], "by_role": "customer"}],
        delivery_otp_hash=hashlib.sha256(pickup_otp.encode()).hexdigest(), otp_attempts=0, refund_paise=0)
    session_client = mongo.client
    if session_client is None: raise HTTPException(503, "Database is unavailable")
    async with session_client.start_session() as session:
        async with await session.start_transaction():
            current_cart = await db.carts.find_one({"user_id": user["_id"]}, session=session)
            if not current_cart: raise HTTPException(409, "Cart changed. Please try checkout again.")
            # A transaction and conditional balance update prevent double spends.
            if billdata["wallet_used_paise"]:
                updated = await db.users.update_one({"_id": user["_id"], "wallet_balance_paise": {"$gte": billdata["wallet_used_paise"]}},
                    {"$inc": {"wallet_balance_paise": -billdata["wallet_used_paise"]}, "$set": {"updated_at": now}}, session=session)
                if not updated.modified_count: raise HTTPException(409, "Wallet balance changed. Review checkout.")
                await db.wallet_transactions.insert_one(new_doc(user_id=user["_id"], type="debit", amount_paise=billdata["wallet_used_paise"], reason="order_payment", order_id=order["_id"], balance_after_paise=user.get("wallet_balance_paise", 0)-billdata["wallet_used_paise"], idempotency_key=f"order:{order_no}"), session=session)
            res = await db.orders.insert_one(order, session=session)
            order_id = res.inserted_id
            if billdata["wallet_used_paise"]:
                await db.wallet_transactions.update_one({"idempotency_key": f"order:{order_no}"}, {"$set": {"order_id": order_id}}, session=session)
            if billdata["coupon_code"]:
                coupon = await db.coupons.find_one({"code": billdata["coupon_code"].upper()}, session=session)
                if coupon:
                    await db.coupon_uses.insert_one(new_doc(coupon_id=coupon["_id"], user_id=user["_id"], order_id=order_id), session=session)
            await db.carts.delete_one({"_id": current_cart["_id"]}, session=session)
            await db.notifications.insert_one(new_doc(user_id=user["_id"], type="order_status", title="Order placed", body=f"Order {order_no} was placed.", link=f"/orders/{order_id}", read=False), session=session)
    order["_id"] = order_id
    return {"order": document(order), "delivery_otp": None}


@customer.get("/orders")
async def customer_orders(user: dict = Depends(require_role("customer"))):
    docs = await get_db().orders.find({"customer_id": user["_id"]}).sort("created_at", -1).limit(100).to_list(100)
    return document(docs)


@customer.get("/orders/{order_id}")
async def customer_order(order_id: str, user: dict = Depends(require_role("customer"))):
    order = await get_db().orders.find_one({"_id": oid(order_id), "customer_id": user["_id"]})
    if not order: raise HTTPException(404, "Order not found")
    result = document(order)
    if order.get("status") in {"picked_up", "delivered"}:
        message = await get_db().fake_outbox.find_one({"order_id": order["_id"], "to": user["email"], "channel": "sms"}, sort=[("created_at", -1)])
        if message and message.get("encrypted"):
            result["delivery_message"] = reveal_text(message["body"])
    return result


@customer.post("/orders/{order_id}/cancel")
async def customer_cancel(order_id: str, payload: StatusInput = Body(default=StatusInput()), user: dict = Depends(require_role("customer"))):
    order = await get_db().orders.find_one({"_id": oid(order_id), "customer_id": user["_id"], "status": "placed"})
    if not order: raise HTTPException(409, "Only a placed order can be cancelled")
    await get_db().orders.update_one({"_id": order["_id"], "status": "placed"}, {"$set": {"status": "cancelled", "cancelled_by": "customer", "cancel_reason": payload.reason or "Customer cancelled", "updated_at": utcnow()}, "$push": {"status_history": {"status": "cancelled", "at": utcnow(), "by_user_id": user["_id"], "by_role": "customer"}}})
    return {"ok": True}


@partner.patch("/status")
async def partner_status(payload: dict = Body(...), user: dict = Depends(require_role("partner"))):
    online = bool(payload.get("online"))
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"partner.online": online, "updated_at": utcnow()}})
    return {"online": online}


@partner.patch("/location")
async def partner_location(payload: dict = Body(...), user: dict = Depends(require_role("partner"))):
    lat, lng = float(payload["latitude"]), float(payload["longitude"])
    point = {"type": "Point", "coordinates": [lng, lat]}
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"partner.last_location": point, "updated_at": utcnow()}})
    return {"ok": True}


@partner.get("/orders/available")
async def available_orders(user: dict = Depends(require_role("partner"))):
    if not user.get("partner", {}).get("online"): raise HTTPException(409, "Go online to see orders")
    orders = await get_db().orders.find({"status": "ready", "partner_id": None}).sort("created_at", 1).limit(50).to_list(50)
    return document(orders)


@partner.post("/orders/{order_id}/accept")
async def partner_accept(order_id: str, user: dict = Depends(require_role("partner"))):
    if not user.get("partner", {}).get("online"): raise HTTPException(409, "Go online first")
    order = await get_db().orders.find_one_and_update({"_id": oid(order_id), "status": "ready", "partner_id": None},
        {"$set": {"partner_id": user["_id"], "updated_at": utcnow()}, "$push": {"status_history": {"status": "ready", "at": utcnow(), "by_user_id": user["_id"], "by_role": "partner"}}}, return_document=ReturnDocument.AFTER)
    if not order: raise HTTPException(409, "Another partner took this order")
    return document(order)


@partner.post("/orders/{order_id}/picked-up")
async def partner_pickup(order_id: str, user: dict = Depends(require_role("partner"))):
    db = get_db(); order = await db.orders.find_one({"_id": oid(order_id), "partner_id": user["_id"], "status": "ready"})
    if not order: raise HTTPException(409, "Order is not ready for pickup")
    updated = await db.orders.update_one({"_id": order["_id"], "partner_id": user["_id"], "status": "ready"}, {"$set": {"status": "picked_up", "updated_at": utcnow()}, "$push": {"status_history": {"status": "picked_up", "at": utcnow(), "by_user_id": user["_id"], "by_role": "partner"}}})
    if not updated.modified_count: raise HTTPException(409, "Order status changed")
    customer_user = await db.users.find_one({"_id": order["customer_id"]})
    await write_fake_message("sms", customer_user["email"], "Delivery OTP", f"Your delivery code for order {order['order_no']} is {order['delivery_otp_hash'][:0]}", order_id=order["_id"])
    # Recover the one-time code by creating a new encrypted message and updating its content is not possible
    # from a hash. The OTP is therefore generated and encrypted at pickup; the matching hash is rotated atomically.
    otp = f"{secrets.randbelow(1000000):06d}"
    await db.orders.update_one({"_id": order["_id"], "partner_id": user["_id"]}, {"$set": {"delivery_otp_hash": hashlib.sha256(otp.encode()).hexdigest()}})
    await db.fake_outbox.update_one({"order_id": order["_id"], "to": customer_user["email"], "channel": "sms"}, {"$set": {"body": protect_text(f"Your delivery code for order {order['order_no']} is {otp}")}})
    await notify(order["customer_id"], "Your order is on the way", f"Order {order['order_no']} is picked up. The OTP is in your delivery message.")
    return {"status": "picked_up"}


@partner.post("/orders/{order_id}/deliver")
async def partner_deliver(order_id: str, payload: DeliveryInput, user: dict = Depends(require_role("partner"))):
    db = get_db(); order = await db.orders.find_one({"_id": oid(order_id), "partner_id": user["_id"], "status": "picked_up"})
    if not order: raise HTTPException(409, "This order is not assigned to you")
    attempts = order.get("otp_attempts", 0)
    valid = secrets.compare_digest(hashlib.sha256(payload.otp.encode()).hexdigest(), order["delivery_otp_hash"])
    if not valid:
        failed = await db.orders.find_one_and_update(
            {"_id": order["_id"], "status": "picked_up", "otp_attempts": {"$lt": 5}},
            [{"$set": {"otp_attempts": {"$add": ["$otp_attempts", 1]}}},
             {"$set": {"otp_locked": {"$gte": ["$otp_attempts", 5]}}}], return_document=ReturnDocument.AFTER)
        if failed and failed["otp_locked"]:
            admin_user = await db.users.find_one({"role": "admin"}, {"_id": 1})
            if admin_user:
                await db.notifications.insert_one(new_doc(user_id=admin_user["_id"], type="otp_failed",
                    order_id=order["_id"], title="Delivery verification paused", body="Five incorrect codes entered.",
                    read=False, alert_status="open"))
        raise HTTPException(400, "Delivery code is incorrect")
    target = order.get("address", {}).get("location", {}).get("coordinates")
    if target:
        distance = haversine_m(target, [payload.longitude, payload.latitude])
        cfg = await db.settings.find_one({"_id": "platform"}) or {}
        if distance > int(cfg.get("otp_radius_m", 200)):
            raise HTTPException(400, "You are too far from the delivery address")
    photo_id = None
    if payload.photo_base64:
        raw = base64.b64decode(payload.photo_base64, validate=True)
        if len(raw) > 5 * 1024 * 1024: raise HTTPException(413, "Photo must be 5 MB or smaller")
        photo_id = await AsyncGridFSBucket(db).upload_from_stream(f"drop-{secrets.token_hex(12)}.jpg", raw, metadata={"kind": "drop_photo", "owner_id": user["_id"], "private": False})
    now = utcnow()
    updated = await db.orders.update_one({"_id": order["_id"], "partner_id": user["_id"], "status": "picked_up", "otp_attempts": {"$lt": 5}}, {"$set": {"status": "delivered", "drop_photo_file_id": photo_id, "drop_location": {"type": "Point", "coordinates": [payload.longitude, payload.latitude]}, "updated_at": now}, "$push": {"status_history": {"status": "delivered", "at": now, "by_user_id": user["_id"], "by_role": "partner"}}})
    if not updated.modified_count: raise HTTPException(409, "Order changed while completing delivery")
    if order["payment"]["to_collect_paise"]:
        balance = user.get("partner", {}).get("cash_in_hand_paise", 0) + order["payment"]["to_collect_paise"]
        async with mongo.client.start_session() as session:
            async with await session.start_transaction():
                await db.cash_ledger.insert_one(new_doc(partner_id=user["_id"], type="collect", amount_paise=order["payment"]["to_collect_paise"], order_id=order["_id"], balance_after_paise=balance), session=session)
                await db.users.update_one({"_id": user["_id"]}, {"$set": {"partner.cash_in_hand_paise": balance}}, session=session)
    earning = {"partner_id": user["_id"], "order_id": order["_id"], "base_paise": 3000, "distance_paise": 0, "tip_paise": order.get("tip_paise", 0), "total_paise": 3000 + order.get("tip_paise", 0)}
    await db.partner_earnings.update_one({"order_id": order["_id"]}, {"$setOnInsert": new_doc(**earning)}, upsert=True)
    await notify(order["customer_id"], "Order delivered", f"Order {order['order_no']} was delivered.")
    return {"status": "delivered", "cash_to_collect_paise": order["payment"]["to_collect_paise"]}


@partner.get("/earnings")
async def partner_earnings(user: dict = Depends(require_role("partner"))):
    docs = await get_db().partner_earnings.find({"partner_id": user["_id"]}).sort("created_at", -1).limit(100).to_list(100)
    return document(docs)


@partner.get("/cash")
async def partner_cash(user: dict = Depends(require_role("partner"))):
    docs = await get_db().cash_ledger.find({"partner_id": user["_id"]}).sort("created_at", -1).limit(100).to_list(100)
    return {"cash_in_hand_paise": user.get("partner", {}).get("cash_in_hand_paise", 0), "ledger": document(docs)}


@partner.post("/cash/deposit")
async def partner_cash_deposit(payload: dict = Body(...), user: dict = Depends(require_role("partner"))):
    amount = int(payload.get("amount_paise", 0))
    current = int(user.get("partner", {}).get("cash_in_hand_paise", 0))
    if amount < 1 or amount > current: raise HTTPException(422, "Deposit must be within the cash balance")
    await get_db().cash_ledger.insert_one(new_doc(partner_id=user["_id"], type="deposit", amount_paise=amount, deposit_ref=str(payload.get("reference", ""))[:100], confirmed_by=None, mismatch=False, balance_after_paise=current-amount, status="pending"))
    await get_db().users.update_one({"_id": user["_id"], "partner.cash_in_hand_paise": {"$gte": amount}}, {"$inc": {"partner.cash_in_hand_paise": -amount}})
    return {"status": "pending_confirmation"}


async def admin_upsert(collection: str, payload: dict, user: dict, object_id: str | None = None):
    db = get_db(); now = utcnow(); values = dict(payload)
    values.pop("_id", None); values.pop("created_at", None); values["updated_at"] = now
    if object_id:
        oid_value = oid(object_id)
        before = await db[collection].find_one({"_id": oid_value})
        if not before: raise HTTPException(404, f"{collection[:-1]} not found")
        await db[collection].update_one({"_id": oid_value}, {"$set": values})
        await record_audit(user, f"{collection}.update", collection, oid_value, before=document(before), after=document(values))
        return document(await db[collection].find_one({"_id": oid_value}))
    values["created_at"] = now
    result = await db[collection].insert_one(values)
    await record_audit(user, f"{collection}.create", collection, result.inserted_id, after=document(values))
    values["_id"] = result.inserted_id
    return document(values)


@admin.get("/db/explorer")
async def db_explorer():
    db = get_db(); result = []
    for name in await db.list_collection_names():
        coll = db[name]
        result.append({"name": name, "count": await coll.count_documents({}), "indexes": document(await coll.index_information()), "sample": document(await coll.find_one({}))})
    return {"database": settings.db_name, "collections": result}


@admin.get("/menu-items")
async def admin_menu_items(restaurant_name: str | None = None):
    query = {"restaurant_name": restaurant_name} if restaurant_name else {}
    return document(await get_db().menu_items.find(query).limit(1000).to_list(1000))


@admin.post("/menu-items", status_code=201)
async def create_menu_item(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    values = dict(payload)
    values["restaurant_name"] = str(values.get("restaurant_name") or "").strip()
    if "item_ids" in values:
        values["item_ids"] = [oid(str(value)) for value in values["item_ids"]]
    values["category_ids"] = [oid(value) for value in values.get("category_ids", [])]
    if values.get("price_paise", 0) < 1: raise HTTPException(422, "Price must be positive paise")
    return await admin_upsert("menu_items", values, user)


@admin.patch("/menu-items/{item_id}")
async def update_menu_item(item_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    if "item_ids" in payload:
        payload["item_ids"] = [oid(str(value)) for value in payload["item_ids"]]
    if "category_ids" in payload:
        payload["category_ids"] = [oid(value) for value in payload["category_ids"]]
    return await admin_upsert("menu_items", payload, user, item_id)


@admin.delete("/menu-items/{item_id}")
async def soft_delete_menu_item(item_id: str, user: dict = Depends(require_role("admin"))):
    result = await get_db().menu_items.update_one({"_id": oid(item_id)}, {"$set": {"deleted": True, "updated_at": utcnow()}})
    if not result.matched_count: raise HTTPException(404, "Dish not found")
    await record_audit(user, "menu_items.soft_delete", "menu_items", oid(item_id))
    return {"ok": True}


@admin.post("/catalog/{collection}", status_code=201)
async def create_catalog(collection: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    if collection == "combos":
        members = [oid(value) for value in payload.get("item_ids", [])]
        dishes = await get_db().menu_items.find({"_id": {"$in": members}, "item_type": {"$ne":"combo"}, "deleted":{"$ne":True}}).to_list(None)
        if not members or len(dishes) != len(set(members)):
            raise HTTPException(422, "Choose existing meals for the combo")
        food_type = max((d["food_type"] for d in dishes), key=["veg","egg","non_veg"].index)
        return await create_menu_item({**payload, "item_type":"combo", "item_ids":members,
            "restaurant_name":payload.get("restaurant_name") or dishes[0]["restaurant_name"], "food_type":food_type,
            "price_paise":payload.get("combo_price_paise",0), "in_stock":payload.get("active",True)}, user)
    if collection not in { "cuisines", "categories", "coupons"}: raise HTTPException(404, "Unsupported catalogue")
    return await admin_upsert(collection, payload, user)


@admin.post("/deals", status_code=201)
async def create_deal(payload: DealInput, user: dict = Depends(require_role("admin"))):
    db = get_db()
    mid = oid(payload.menu_item_id)
    dish = await db.menu_items.find_one({"_id": mid, "in_stock": True, "deleted": {"$ne": True}})
    if not dish: raise HTTPException(422, "Choose an available meal")
    starts, ends = datetime.fromisoformat(payload.starts_at), datetime.fromisoformat(payload.ends_at)
    if starts.tzinfo is None or ends.tzinfo is None or ends <= starts: raise HTTPException(422, "Deal dates must include a timezone and end after they start")
    if payload.deal_price_paise >= dish["price_paise"]: raise HTTPException(422, "Deal price must be lower than menu price")
    doc = new_doc( menu_item_id=mid, original_price_paise=dish["price_paise"], deal_price_paise=payload.deal_price_paise,
                  portions_total=payload.portions_total, portions_left=payload.portions_total, starts_at=starts, ends_at=ends,
                  **({"location": dish["location"]} if dish.get("location") else {}), status="live" if starts <= utcnow() < ends else "scheduled")
    res = await db.deals.insert_one(doc); await record_audit(user, "deals.create", "deals", res.inserted_id)
    doc["_id"] = res.inserted_id; return document(doc)


@admin.get("/orders")
async def admin_orders(status: str | None = None):
    query = {"status": status} if status else {}
    return document(await get_db().orders.find(query).sort("created_at", -1).limit(200).to_list(200))


@admin.post("/orders/{order_id}/{action}")
async def admin_order_action(order_id: str, action: str, payload: StatusInput = Body(default=StatusInput()), user: dict = Depends(require_role("admin"))):
    db = get_db(); oid_value = oid(order_id); order = await db.orders.find_one({"_id": oid_value})
    allowed = {"accept": ("placed", "accepted"), "preparing": ("accepted", "preparing"), "ready": ("preparing", "ready"), "cancel": ("placed", "cancelled")}
    if action not in allowed: raise HTTPException(404, "Unknown order action")
    old, new = allowed[action]
    if not order or order["status"] != old: raise HTTPException(409, "Order cannot make that status move")
    now = utcnow(); update = {"status": new, "updated_at": now}
    if action == "accept": update["prep_time_min"] = payload.prep_time_min
    if action == "cancel": update.update({"cancelled_by": "admin", "cancel_reason": payload.reason or "Cancelled by admin"})
    result = await db.orders.update_one({"_id": oid_value, "status": old}, {"$set": update, "$push": {"status_history": {"status": new, "at": now, "by_user_id": user["_id"], "by_role": "admin"}}})
    if not result.modified_count: raise HTTPException(409, "Order was updated by another request")
    await record_audit(user, f"orders.{action}", "orders", oid_value, before={"status": old}, after={"status": new})
    await notify(order["customer_id"], f"Order {new}", f"Your order is now {new}.")
    return {"status": new}


@admin.get("/users")
async def admin_users(role: str | None = None):
    query = {"role": role} if role else {}
    docs = await get_db().users.find(query, {"password_hash": 0}).limit(500).to_list(500)
    return document(docs)


@admin.post("/users/{user_id}/{action}")
async def admin_user_action(user_id: str, action: str, payload: dict = Body(default={}), user: dict = Depends(require_role("admin"))):
    if action not in {"approve", "block", "unblock"}: raise HTTPException(404, "Unknown action")
    target_id = oid(user_id); target = await get_db().users.find_one({"_id": target_id})
    if not target: raise HTTPException(404, "User not found")
    if action == "approve" and target["role"] == "partner": values = {"status": "active"}
    elif action == "block": values = {"status": "blocked", "block_reason": str(payload.get("reason", ""))[:300], "token_version": target.get("token_version", 0) + 1}
    elif action == "unblock": values = {"status": "active", "block_reason": None, "failed_logins": 0, "token_version": target.get("token_version", 0) + 1}
    else: raise HTTPException(409, "Only delivery partners require approval")
    await get_db().users.update_one({"_id": target_id}, {"$set": {**values, "updated_at": utcnow()}})
    await record_audit(user, f"users.{action}", "users", target_id, before={"status": target["status"]}, after=values)
    return {"status": values["status"]}


@admin.post("/wallet/adjust")
async def wallet_adjust(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    target_id = oid(str(payload.get("user_id", ""))); amount = int(payload.get("amount_paise", 0)); reason = str(payload.get("reason", "")).strip()
    if amount == 0 or not reason: raise HTTPException(422, "A non-zero amount and reason are required")
    db = get_db(); target = await db.users.find_one({"_id": target_id})
    if not target: raise HTTPException(404, "User not found")
    after = target.get("wallet_balance_paise", 0) + amount
    if after < 0: raise HTTPException(409, "Adjustment would make the balance negative")
    key = f"admin:{user['_id']}:{secrets.token_urlsafe(12)}"
    async with mongo.client.start_session() as session:
        async with await session.start_transaction():
            await db.users.update_one({"_id": target_id, "wallet_balance_paise": target.get("wallet_balance_paise", 0)}, {"$set": {"wallet_balance_paise": after, "updated_at": utcnow()}}, session=session)
            await db.wallet_transactions.insert_one(new_doc(user_id=target_id, type="credit" if amount > 0 else "debit", amount_paise=abs(amount), reason="admin_adjust", by_admin_id=user["_id"], balance_after_paise=after, idempotency_key=key, note=reason), session=session)
    await record_audit(user, "wallet.adjust", "users", target_id, before={"balance_paise": target.get("wallet_balance_paise", 0)}, after={"balance_paise": after, "reason": reason})
    return {"balance_paise": after}


@admin.get("/cash")
async def admin_cash():
    return document(await get_db().cash_ledger.find({"type": "deposit", "status": "pending"}).sort("created_at", 1).to_list(500))


@admin.post("/cash/{entry_id}/mismatch")
async def flag_deposit(entry_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    reason = str(payload.get("reason", "")).strip()
    if not reason:
        raise HTTPException(422, "Enter a mismatch reason")
    db = get_db()
    entry_id = oid(entry_id)
    async with mongo.client.start_session() as session:
        async with await session.start_transaction():
            result = await db.cash_ledger.update_one(
                {"_id": entry_id, "type": "deposit", "status": "pending"},
                {"$set": {"status": "mismatch", "mismatch_reason": reason, "updated_at": utcnow()}}, session=session)
            if not result.modified_count:
                raise HTTPException(409, "Deposit is no longer pending")
            await db.notifications.insert_one(new_doc(user_id=user["_id"], cash_entry_id=entry_id, type="cash_mismatch",
                title="Deposit needs correction", body=reason, read=False, alert_status="open"), session=session)
    return {"status": "mismatch"}


@admin.post("/cash/{entry_id}/confirm")
async def confirm_deposit(entry_id: str, user: dict = Depends(require_role("admin"))):
    db = get_db(); entry = await db.cash_ledger.find_one_and_update({"_id": oid(entry_id), "type": "deposit", "status": "pending"}, {"$set": {"status": "confirmed", "confirmed_by": user["_id"], "updated_at": utcnow()}}, return_document=ReturnDocument.AFTER)
    if not entry: raise HTTPException(404, "Pending deposit not found")
    await record_audit(user, "cash.deposit.confirm", "cash_ledger", entry["_id"])
    return {"status": "confirmed"}


@router.post("/partner/cash/deposit")
async def partner_deposit_alias(payload: dict = Body(...), user: dict = Depends(require_role("partner"))):
    return await partner_cash_deposit(payload, user)


@admin.get("/complaints")
async def admin_complaints(status: str | None = None):
    query = {"status": status} if status else {}
    return document(await get_db().complaints.find(query).sort("created_at", -1).limit(300).to_list(300))


@customer.post("/complaints", status_code=201)
async def create_complaint(payload: dict = Body(...), user: dict = Depends(require_role("customer"))):
    order = await get_db().orders.find_one({"_id": oid(str(payload.get("order_id", ""))), "customer_id": user["_id"], "status": "delivered"})
    if not order: raise HTTPException(404, "Delivered order not found")
    cfg = await get_db().settings.find_one({"_id": "platform"}) or {}
    if utcnow() - order["updated_at"] > timedelta(hours=int(cfg.get("complaint_window_hrs", 2))): raise HTTPException(409, "The complaint window has closed")
    count = await get_db().complaints.count_documents({"ticket_no": {"$regex": f"^FD-{datetime.now():%Y%m%d}-"}})
    ticket = f"FD-{datetime.now():%Y%m%d}-{count+1:04d}"
    complaint = new_doc(ticket_no=ticket, order_id=order["_id"], raised_by=user["_id"], against=payload.get("against", "app"), type=payload.get("type", "other"), description=str(payload.get("description", ""))[:2000], photo_file_ids=[], status="open")
    result = await get_db().complaints.insert_one(complaint); complaint["_id"] = result.inserted_id
    return document(complaint)


@customer.get("/complaints")
async def customer_complaints(user: dict = Depends(require_role("customer"))):
    return document(await get_db().complaints.find({"raised_by": user["_id"]}).sort("created_at", -1).to_list(100))


@admin.post("/complaints/{complaint_id}/decide")
async def decide_complaint(complaint_id: str, payload: DecisionInput, user: dict = Depends(require_role("admin"))):
    db = get_db(); cid = oid(complaint_id); complaint = await db.complaints.find_one({"_id": cid, "status": "open"})
    if not complaint: raise HTTPException(404, "Open complaint not found")
    action = payload.action; now = utcnow()
    if action == "refund":
        amount = payload.refund_paise
        if amount <= 0: raise HTTPException(422, "Enter a refund amount in paise")
        userdoc = await db.users.find_one({"_id": complaint["raised_by"]})
        if not userdoc: raise HTTPException(404, "Customer no longer exists")
        before = userdoc.get("wallet_balance_paise", 0); after = before + amount
        async with mongo.client.start_session() as session:
            async with await session.start_transaction():
                credited = await db.users.update_one({"_id": userdoc["_id"], "wallet_balance_paise": before}, {"$set": {"wallet_balance_paise": after, "updated_at": now}}, session=session)
                if not credited.modified_count:
                    raise HTTPException(409, "Wallet balance changed. Retry the decision.")
                await db.wallet_transactions.insert_one(new_doc(user_id=userdoc["_id"], type="credit", amount_paise=amount, reason="refund", order_id=complaint["order_id"], by_admin_id=user["_id"], balance_after_paise=after, idempotency_key=f"complaint:{cid}"), session=session)
                decision = await db.complaints.update_one({"_id": cid, "status": "open"}, {"$set": {"status": "solved", "decision": {"action": action, "refund_paise": amount, "by": user["_id"], "at": now, "note": payload.note}, "updated_at": now}}, session=session)
                if not decision.matched_count:
                    raise HTTPException(409, "Complaint already decided")
    else:
        decision = await db.complaints.update_one({"_id": cid, "status": "open"}, {"$set": {"status": "solved" if action == "replacement" else "rejected", "decision": {"action": action, "refund_paise": 0, "by": user["_id"], "at": now, "note": payload.note}, "updated_at": now}})
        if not decision.matched_count:
            raise HTTPException(409, "Complaint already decided")
    await record_audit(user, f"complaints.{action}", "complaints", cid, after={"refund_paise": payload.refund_paise, "note": payload.note})
    return {"status": "rejected" if action == "reject" else "solved"}


@customer.post("/reviews", status_code=201)
async def create_review(payload: dict = Body(...), user: dict = Depends(require_role("customer"))):
    oid_value = oid(str(payload.get("order_id", "")))
    field = payload.get("kind", "food")
    if field not in ("food", "partner"):
        raise HTTPException(422, "Choose food or partner")
    stars = payload.get("stars", payload.get("food_stars"))
    if type(stars) is not int or not 1 <= stars <= 5:
        raise HTTPException(422, "Rating must be from 1 to 5")
    key = field + "_review"
    review = {"stars": stars, "text": str(payload.get("text", ""))[:500], "hidden": False, "created_at": utcnow()}
    query = {"_id": oid_value, "customer_id": user["_id"], "status": "delivered", key: {"$exists": False}}
    if field == "partner":
        query["partner_id"] = {"$type": "objectId"}
    result = await get_db().orders.update_one(query, {"$set": {key: review}})
    if not result.matched_count:
        raise HTTPException(409, "No eligible delivered order for this review")
    return document(review)


@admin.post("/orders/{order_id}/reviews/{kind}/hide")
async def hide_order_review(order_id: str, kind: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    reason = str(payload.get("reason", "")).strip()
    if kind not in ("food", "partner") or not reason:
        raise HTTPException(422, "Select a review and enter a reason")
    field = kind + "_review"
    target = oid(order_id)
    result = await get_db().orders.update_one({"_id": target, field: {"$exists": True}},
        {"$set": {field + ".hidden": True, field + ".hide_reason": reason}})
    if not result.matched_count:
        raise HTTPException(404, "Review not found")
    await record_audit(user, "reviews.hide", "orders", target, after={"kind": kind, "reason": reason})
    return {"hidden": True}


@customer.get("/notifications")
async def customer_notifications(user: dict = Depends(require_role("customer"))):
    return document(await get_db().notifications.find({"user_id": user["_id"]}).sort("created_at", -1).limit(100).to_list(100))


@customer.get("/fake-inbox")
async def customer_fake_inbox(user: dict = Depends(require_role("customer"))):
    messages = await get_db().fake_outbox.find({"to": user["email"]}).sort("created_at", -1).limit(100).to_list(100)
    for message in messages:
        if message.get("encrypted"): message["body"] = reveal_text(message["body"])
    return document(messages)


@admin.get("/settings")
async def read_settings():
    result = await get_db().settings.find_one({"_id": "platform"})
    return document(result or {"_id": "platform"})


@admin.patch("/settings")
async def update_settings(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    allowed = {"restaurant_timeout_min", "partner_cash_limit_paise", "otp_radius_m", "complaint_window_hrs", "fees", "gst_pct"}
    values = {k: v for k, v in payload.items() if k in allowed}
    if not values: raise HTTPException(422, "No supported settings supplied")
    before = await get_db().settings.find_one({"_id": "platform"})
    await get_db().settings.update_one({"_id": "platform"}, {"$set": {**values, "updated_at": utcnow(), "updated_by": user["_id"]}}, upsert=True)
    await record_audit(user, "settings.update", "settings", "platform", before=document(before), after=document(values))
    return document(await get_db().settings.find_one({"_id": "platform"}))


@admin.get("/alerts")
async def admin_alerts():
    return document(await get_db().notifications.find({"alert_status": "open"}).sort("created_at", -1).limit(300).to_list(300))


@admin.get("/audit-logs")
async def admin_audit_logs():
    return document(await get_db().audit_logs.find({}).sort("created_at", -1).limit(500).to_list(500))


@admin.get("/fake-outbox")
async def admin_outbox():
    messages = await get_db().fake_outbox.find({}).sort("created_at", -1).limit(300).to_list(300)
    for message in messages:
        if message.get("encrypted"): message["body"] = "Encrypted message; intended recipient can view it in their demo inbox."
    return document(messages)


@admin.post("/files", status_code=201)
async def upload_file(file: UploadFile = File(...), user: dict = Depends(require_role("admin"))):
    content_type = file.content_type or ""
    if content_type not in {"image/jpeg", "image/png", "application/pdf"}: raise HTTPException(415, "Only JPG, PNG, or PDF files are accepted")
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024: raise HTTPException(413, "File must be 5 MB or smaller")
    bucket = AsyncGridFSBucket(get_db())
    file_id = await bucket.upload_from_stream(f"{secrets.token_hex(16)}", data, metadata={"kind": "admin_upload", "owner_id": user["_id"], "private": content_type == "application/pdf"})
    await record_audit(user, "files.upload", "files", file_id)
    return {"file_id": str(file_id), "content_type": content_type, "length": len(data)}


@admin.post("/cash/{entry_id}/confirm")
async def confirm_partner_deposit(entry_id: str, user: dict = Depends(require_role("admin"))):
    return await confirm_deposit(entry_id, user)


router.include_router(customer)
router.include_router(partner)
router.include_router(admin)

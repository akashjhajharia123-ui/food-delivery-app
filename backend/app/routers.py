import difflib
import re
import asyncio
import base64
import hashlib
import json
import logging
import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from bson import ObjectId
from fastapi import APIRouter, Body, Cookie, Depends, File, HTTPException, Path, Query, Request, Response, UploadFile
from gridfs import AsyncGridFSBucket
from pymongo import ReturnDocument
from pymongo.errors import OperationFailure

from app.core.config import settings
from app.email_auth import register_customer, password_hash, signed_in, email_router
from app.core.deps import current_user, public_user, require_role
from app.core.responses import EnvelopeRoute
from app.core.secure_fields import protect_text, reveal_text
from app.core.security import create_token, hash_password, verify_password
from app.core.serialization import document
from app.admin_security import CATALOG_SAMPLE, USER_SUMMARY, ORDER_SUMMARY, OUTBOX_SUMMARY, redact
from app.db import mongo
from app.db.mongo import get_db
from app.schemas import CartItemInput, CartQtyInput, DecisionInput, DeliveryInput, LoginRequest, RegisterRequest, StatusInput

router = APIRouter(route_class=EnvelopeRoute)
# Browsing is public so guests can look at meals without an account.
browse = APIRouter(prefix="/customer", route_class=EnvelopeRoute)
customer = APIRouter(prefix="/customer", dependencies=[Depends(require_role("customer"))], route_class=EnvelopeRoute)
partner = APIRouter(prefix="/partner", dependencies=[Depends(require_role("partner"))], route_class=EnvelopeRoute)
admin = APIRouter(prefix="/admin", dependencies=[Depends(require_role("admin"))], route_class=EnvelopeRoute)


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


async def notify(user_id: ObjectId, title: str, body: str, link: str = "", *, session=None):
    await get_db().notifications.insert_one(new_doc(user_id=user_id, type="order_status", title=title, body=body, link=link, read=False), session=session)


async def write_fake_message(channel: str, recipient: str, subject: str, text: str, *, session=None, **extra):
    # Fake messages are encrypted at rest. The demo inbox decrypts only for the intended recipient.
    await get_db().fake_outbox.insert_one(new_doc(
        channel=channel, to=recipient, subject=subject, body=protect_text(text), encrypted=True, **extra,
    ), session=session)


def new_delivery_code(previous_hash=None):
    """Use the existing six-digit delivery code and hash format; never reuse the current code."""
    while True:
        code = f"{secrets.randbelow(1_000_000):06d}"
        digest = hashlib.sha256(code.encode()).hexdigest()
        if digest != previous_hash:
            return code, digest


async def queue_delivery_code(order, customer_user, code, *, session):
    recipient = (order.get("recipient") or {}).get("phone") or (customer_user or {}).get("phone") or (customer_user or {}).get("email")
    if not recipient:
        raise HTTPException(409, "The customer has no phone or email for the delivery code")
    await write_fake_message(
        "sms", recipient, "Delivery code",
        f"Your delivery code for order {order['order_no']} is {code}. Share it with the rider only when you get your food.",
        order_id=order["_id"], session=session,
    )


def haversine_m(a: list[float], b: list[float]) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


@router.post("/auth/register", status_code=201)
async def register(payload: RegisterRequest, request: Request, response: Response):
    if payload.role == "customer":
        return await register_customer(payload, request, response)
    if len(payload.password) < 10 or len(payload.password.encode()) > 72:
        raise HTTPException(422, "Use at least 10 characters and at most 72 bytes.")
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
    if not user or "deleted_at" in user or (payload.customer_only and user["role"] != "customer"):
        # Keep response and timing similar for unknown emails.
        hash_password("constant-time-placeholder-password")
        raise HTTPException(401, "Email or password is incorrect")
    now = utcnow()
    if user.get("locked_until") and user["locked_until"].replace(tzinfo=timezone.utc) > now:
        raise HTTPException(423, "Too many attempts. Try again in 15 minutes.")
    if not verify_password(payload.password, user["password_hash"]):
        fails = user.get("failed_logins", 0) + 1
        changes = {"failed_logins": fails, "updated_at": now}
        if fails >= 5:
            changes.update({"failed_logins": 0, "locked_until": now + timedelta(minutes=15)})
        await db.users.update_one({"_id": user["_id"]}, {"$set": changes})
        raise HTTPException(401, "Email or password is incorrect")
    if user.get("email_verification"):
        raise HTTPException(403, "Verify your email first. Register again if the link expired.")
    if user.get("status") != "active":
        raise HTTPException(403, "This account is pending approval or blocked")
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"failed_logins": 0, "locked_until": None, "updated_at": now}})
    response.set_cookie("access_token", create_token(user), httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=settings.jwt_expire_minutes * 60, path="/")
    if user["role"] == "admin":
        await record_audit(user, "auth.login", "user", user["_id"], after={"role": user["role"]})

    if user["role"] == "customer":
        await merge_guest_cart(user["_id"], request.cookies.get("guest_id"), response)
    return {"user": public_user(user)}


@router.post("/auth/logout")
async def logout(response: Response, user: dict = Depends(current_user)):
    if user["role"] == "admin":
        from app.admin_operations import atomic, audit
        db = get_db()
        async def work(session):
            revision = user["token_version"] if "token_version" in user else {"$exists": False}
            result = await db.users.update_one({"_id": user["_id"], "token_version": revision},
                {"$inc": {"token_version": 1}, "$set": {"updated_at": utcnow()}}, session=session)
            if result.modified_count:
                await audit(db, session, user, "auth.logout", "user", user["_id"], None, None, "Admin signed out")
        await atomic(work)
    response.delete_cookie("access_token", path="/")
    return {"ok": True}


@router.get("/auth/customer-session")
async def customer_session(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    try:
        user = await current_user(request.cookies.get("access_token"))
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        return {"user": None}
    return {"user": public_user(user) if user["role"] == "customer" else None}


@customer.patch("/profile")
async def save_name(payload: dict, user: dict = Depends(current_user)):
    name = payload.get("name")
    name = name.strip() if isinstance(name, str) else ""
    if not (1 <= len(name) <= 60 and name[0].isalpha()
            and all(c.isalpha() or c in " .'-" for c in name)):
        raise HTTPException(422, "Enter a valid name.")
    updated = await get_db().users.find_one_and_update(
        {"_id": user["_id"], "status": "active", "role": "customer"},
        {"$set": {"name": name.strip(), "updated_at": utcnow()}},
        return_document=ReturnDocument.AFTER)
    if not updated:
        raise HTTPException(403, "Account unavailable.")
    return {"user": public_user(updated)}


@router.get("/auth/me")
async def me(user: dict = Depends(current_user)):
    return {"user": public_user(user)}


@router.post("/auth/change-password")
async def change_password(payload: dict = Body(...), response: Response = None, user: dict = Depends(current_user)):
    if not user.get("password_hash") or not verify_password(str(payload.get("current_password", "")), user["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    password = str(payload.get("new_password", ""))
    if user["role"] == "customer":
        hashed = await password_hash(password)
        updated = await get_db().users.find_one_and_update(
            {"_id": user["_id"], "password_hash": user["password_hash"], "status": "active"},
            {"$set": {"password_hash": hashed, "updated_at": utcnow()},
             "$inc": {"token_version": 1}, "$unset": {"password_reset": ""}},
            return_document=ReturnDocument.AFTER)
        if not updated:
            raise HTTPException(409, "Sign in again.")
        return signed_in(updated, response)
    if len(password) < 10 or len(password.encode()) > 72:
        raise HTTPException(422, "Password must be at least 10 characters")
    await get_db().users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": hash_password(password), "updated_at": utcnow()}, "$inc": {"token_version": 1}, "$unset": {"password_reset": ""}})
    if response:
        response.delete_cookie("access_token", path="/")
    return {"ok": True, "message": "Password changed. Sign in again."}


@router.get("/health")
async def health():
    await get_db().command("ping")
    return {"ok": True, "database": settings.db_name}


async def bestseller_ids(db, top: int = 3) -> set:
    """The meals ordered most in the last 30 days (delivered orders only)."""
    since = utcnow() - timedelta(days=30)
    rows = await (await db.orders.aggregate([
        {"$match": {"status": "delivered", "created_at": {"$gte": since}}},
        {"$unwind": "$items"},
        {"$group": {"_id": "$items.menu_item_id", "qty": {"$sum": "$items.qty"}}},
        {"$sort": {"qty": -1}}, {"$limit": top}])).to_list(top)
    return {row["_id"] for row in rows}


def labelled(items: list, best: set) -> list:
    for item in items:
        item["bestseller"] = item["_id"] in best
    return document(items)


@browse.get("/home")
async def customer_home():
    db = get_db()
    categories = await db.categories.find({"hidden": {"$ne": True}}).sort("order", 1).to_list(100)
    cuisines = await db.cuisines.find({"hidden": {"$ne": True}}, {"name": 1}).sort("name", 1).to_list(100)
    items = await db.menu_items.find({"in_stock": True, "deleted": {"$ne": True}}).limit(100).to_list(100)
    return {"categories": document(categories), "cuisines": document(cuisines), "items": labelled(items, await bestseller_ids(db))}


@browse.get("/meals")
async def list_meals(category: str | None = None, cuisine: str | None = None):
    query = {"in_stock": True, "deleted": {"$ne": True}}
    if category:
        query["category_ids"] = oid(category)
    if cuisine:
        query["cuisine_id"] = oid(cuisine)
    db = get_db()
    return labelled(await db.menu_items.find(query).sort("name", 1).to_list(None), await bestseller_ids(db))


@browse.get("/meals/{meal_id}/photo")
async def meal_photo_public(meal_id: str):
    """Serve a meal photo uploaded by the admin. Only public meal photos, never private files."""
    db = get_db()
    meal = await db.menu_items.find_one({"_id": oid(meal_id), "deleted": {"$ne": True}}, {"photo_file_id": 1})
    record = meal and meal.get("photo_file_id") and await db.files.find_one(
        {"_id": meal["photo_file_id"], "metadata.kind": "meal_photo", "metadata.private": False})
    if not record:
        raise HTTPException(404, "No photo for this meal.")
    stream = await AsyncGridFSBucket(db).open_download_stream(record.get("gridfs_id") or record["_id"])
    raw = await stream.read(5 * 1024 * 1024 + 1)
    if record["contentType"] not in ("image/png", "image/jpeg") or len(raw) > 5 * 1024 * 1024:
        raise HTTPException(404, "No photo for this meal.")
    return Response(content=raw, media_type=record["contentType"],
                    headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})


async def combo_parts_available(db, combo: dict) -> bool:
    ids = combo.get("item_ids", [])
    return await db.menu_items.count_documents({"_id": {"$in": ids}, "in_stock": True, "deleted": {"$ne": True}}) == len(set(ids))


@browse.get("/meals/{meal_id}")
async def meal_details(meal_id: str):
    # Full details for one meal: options, add-ons and, for a combo, the meals inside it.
    db = get_db()
    meal = await db.menu_items.find_one({"_id": oid(meal_id), "deleted": {"$ne": True}})
    if not meal:
        raise HTTPException(404, "Meal not found")
    if meal.get("item_type") == "combo":
        parts = await db.menu_items.find({"_id": {"$in": meal.get("item_ids", [])}},
                                         {"name": 1, "food_type": 1, "restaurant_name": 1}).to_list(20)
        meal["combo_meals"] = parts
        meal["in_stock"] = meal.get("in_stock", False) and await combo_parts_available(db, meal)
    return document(meal)


# Hindi/Hinglish and English names for the same food, plus common spellings.
ALIASES = [{"aloo", "alu", "potato", "batata"}, {"chicken", "murgh", "murg", "kozhi"}, {"egg", "eggs", "anda", "ande"},
           {"noodles", "noodle", "chowmein", "chow"}, {"biryani", "biriyani", "briyani", "biriani"}, {"dosa", "dosai", "dosha"},
           {"paneer", "panir"}, {"burger", "burgers"}, {"pizza", "pizzas", "piza"}, {"gulab", "gulaab"},
           {"jamun", "jamoon", "jamon"}, {"veg", "vegetable", "sabzi"}, {"cheese", "cheesy"}, {"masala", "masaala"}]


def word_options(word: str) -> set:
    word = word.lower()
    return next((group for group in ALIASES if word in group), {word})


def close_enough(word: str, name: str) -> bool:
    """Spelling tolerance: 'biryan', 'margerita' and 'panner' still find the meal."""
    options = word_options(word)
    return any(any(o in part or difflib.SequenceMatcher(None, o, part).ratio() >= 0.78 for o in options)
               for part in re.findall(r"[a-z]+", name.lower()))


@browse.get("/search")
async def search(q: str = Query(min_length=2, max_length=100)):
    # Reading results never saves history; signed-in customers save a search with POST /customer/searches.
    text = q.strip()
    words = text.split()
    if not words:
        return {"items": []}
    db = get_db()
    category_ids = await db.categories.distinct("_id", {"name": {"$regex": "^" + re.escape(text) + "$", "$options": "i"}})
    terms = [{"name": {"$regex": "|".join(re.escape(o) for o in word_options(w)), "$options": "i"}} for w in words]
    query = {"$or": [{"$and": terms}, {"category_ids": {"$in": category_ids}}], "deleted": {"$ne": True}}
    items = await db.menu_items.find(query).sort("name", 1).to_list(200)
    if not items:
        # Nothing matched exactly: try close spellings across the (small) menu.
        menu = await db.menu_items.find({"deleted": {"$ne": True}}).to_list(500)
        items = [m for m in menu if all(close_enough(w, m["name"]) for w in words)]
    # Available meals first; sold-out meals stay visible at the bottom.
    items.sort(key=lambda item: not item.get("in_stock", False))
    return {"items": labelled(items, await bestseller_ids(db))}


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
    return document(cart) if cart else {"items": []}


def line_key(line: dict) -> tuple:
    return (line["menu_item_id"], tuple(sorted((line.get("choices") or {}).items())),
            tuple(sorted(line.get("add_ons") or [])), (line.get("note") or "").strip())


async def merge_guest_cart(user_id: ObjectId, guest_id: str | None, response: Response):
    """Move a guest's cart into the customer's cart once, right after they sign in.

    Identical lines combine (up to 50); different ones stay separate. The guest cart is deleted
    in the same transaction, so the merge can never happen twice."""
    if not guest_id:
        return
    response.delete_cookie("guest_id", path="/")
    db = get_db()

    async def move(session):
        guest = await db.carts.find_one_and_delete({"guest_id": guest_id}, session=session)
        if not guest or not guest.get("items"):
            return
        mine = await db.carts.find_one({"user_id": user_id}, session=session)
        lines = [dict(line) for line in (mine or {}).get("items", [])]
        for line in guest["items"]:
            same = next((x for x in lines if line_key(x) == line_key(line)), None)
            if same:
                same["qty"] = min(50, same["qty"] + line["qty"])
            elif len(lines) < 100:
                lines.append(line)
        now = utcnow()
        await db.carts.update_one({"user_id": user_id}, {"$set": {"items": lines, "updated_at": now},
                                                         "$setOnInsert": {"created_at": now}}, upsert=True, session=session)

    async with db.client.start_session() as session:
        await session.with_transaction(move)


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
        if user.get("role") == "customer":
            await merge_guest_cart(user["_id"], guest_id, response)
        cart = await get_db().carts.find_one({"user_id": user["_id"]})
    else:
        guest_id = guest_id or str(uuid.uuid4())
        response.set_cookie("guest_id", guest_id, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=604800, path="/")
        cart = await get_db().carts.find_one({"guest_id": guest_id})
    return document(cart) if cart else {"items": []}


def check_customization(item: dict, choices: dict[str, str], add_ons: list[str]) -> int:
    """Reject choices the meal does not offer and return the price of one customized meal in paise."""
    groups = {g["name"]: g for g in item.get("option_groups", [])}
    unknown = set(choices) - set(groups)
    if unknown:
        raise HTTPException(422, f"Unknown option: {sorted(unknown)[0]}")
    price = item["price_paise"]
    for name, group in groups.items():
        picked = choices.get(name)
        if picked is None:
            if group.get("required"):
                raise HTTPException(422, f"Choose {name}")
            continue
        choice = next((c for c in group.get("choices", []) if c["name"] == picked), None)
        if not choice:
            raise HTTPException(422, f"{picked} is not a {name} option")
        price += choice["extra_paise"]
    if len(set(add_ons)) != len(add_ons):
        raise HTTPException(422, "Each add-on can be picked once")
    extras = {a["name"]: a["extra_paise"] for a in item.get("add_ons", [])}
    for name in add_ons:
        if name not in extras:
            raise HTTPException(422, f"Unknown add-on: {name}")
        price += extras[name]
    return price


async def cart_writer(response: Response, guest_id: str | None, access_token: str | None) -> dict:
    """The cart a write goes to: the signed-in customer's, or the guest's (creating the guest cookie if needed)."""
    user = None
    if access_token:
        try:
            claim = jwt.decode(access_token, settings.jwt_secret, algorithms=["HS256"])
            user = await get_db().users.find_one({"_id": ObjectId(claim["sub"]), "role": "customer", "status": "active",
                                                   "token_version": claim.get("token_version")})
        except Exception:
            user = None
    if user:
        await merge_guest_cart(user["_id"], guest_id, response)
        return {"user_id": user["_id"]}
    guest_id = guest_id or str(uuid.uuid4())
    response.set_cookie("guest_id", guest_id, httponly=True, secure=settings.cookie_secure, samesite="lax", max_age=604800, path="/")
    return {"guest_id": guest_id}


async def put_line_in_cart(db, owner: dict, item_id: ObjectId, choices: dict, add_ons: list, note: str | None, qty: int) -> dict:
    """Add a checked line to a cart: raise the quantity of an identical line, or add a new line. Max 50 per line."""
    # Store choices in a fixed order so the same customization always looks the same.
    line = {"menu_item_id": item_id, "choices": dict(sorted(choices.items())),
            "add_ons": sorted(add_ons), "note": (note or "").strip()}
    now = utcnow()
    # Same meal with the same choices: raise the quantity of the existing line in one atomic step.
    cart = await db.carts.find_one_and_update(
        {**owner, "items": {"$elemMatch": {**line, "qty": {"$lte": 50 - qty}}}},
        {"$inc": {"items.$.qty": qty}, "$set": {"updated_at": now}}, return_document=ReturnDocument.AFTER)
    if not cart:
        if await db.carts.count_documents({**owner, "items": {"$elemMatch": line}}):
            raise HTTPException(422, "You can add up to 50 of the same meal")
        cart = await db.carts.find_one_and_update(owner, {
            "$push": {"items": {**line, "qty": qty}}, "$set": {"updated_at": now},
            "$setOnInsert": {"created_at": now}}, upsert=True, return_document=ReturnDocument.AFTER)
    return cart


@router.post("/customer/cart/items")
async def add_cart_item(payload: CartItemInput, response: Response, guest_id: str | None = Cookie(default=None), access_token: str | None = Cookie(default=None)):
    db = get_db()
    owner = await cart_writer(response, guest_id, access_token)
    item_id = oid(payload.menu_item_id)
    item = await db.menu_items.find_one({"_id": item_id, "in_stock": True, "deleted": {"$ne": True}})
    if not item or (item.get("item_type") == "combo" and not await combo_parts_available(db, item)):
        raise HTTPException(404, "Dish is unavailable")
    unit_price = check_customization(item, payload.choices, payload.add_ons)
    cart = await put_line_in_cart(db, owner, item_id, payload.choices, payload.add_ons, payload.note, payload.qty)
    return {"ok": True, "unit_price_paise": unit_price, "items": document(cart["items"])}


@router.patch("/customer/cart/items/{index}")
async def edit_cart_line(payload: CartQtyInput, response: Response, index: int = Path(ge=0, le=99),
                         guest_id: str | None = Cookie(default=None), access_token: str | None = Cookie(default=None)):
    # The meal id must match too, so a stale screen cannot change the wrong line.
    db = get_db()
    owner = await cart_writer(response, guest_id, access_token)
    target = {**owner, f"items.{index}.menu_item_id": oid(payload.menu_item_id)}
    if payload.qty:
        change = {"$set": {f"items.{index}.qty": payload.qty, "updated_at": utcnow()}}
    else:
        rest = {"$slice": ["$items", index + 1, {"$max": [1, {"$size": "$items"}]}]}
        change = [{"$set": {"items": {"$concatArrays": [{"$slice": ["$items", index]}, rest]} if index else rest,
                            "updated_at": utcnow()}}]
    cart = await db.carts.find_one_and_update(target, change, return_document=ReturnDocument.AFTER)
    if not cart:
        raise HTTPException(404, "Cart line not found")
    return {"ok": True, "items": document(cart["items"])}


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
    """Commit pickup, verification state and the simulated code message together."""
    from app.admin_operations import atomic
    db, target = get_db(), oid(order_id)

    async def work(session):
        query = {"_id": target, "partner_id": user["_id"], "status": "ready"}
        order = await db.orders.find_one(query, session=session)
        if not order:
            raise HTTPException(409, "Order is not ready for pickup")
        customer_user = await db.users.find_one(
            {"_id": order["customer_id"]}, {"phone": 1, "email": 1}, session=session)
        otp, digest = new_delivery_code(order.get("delivery_otp_hash"))
        now = utcnow()
        updated = await db.orders.update_one(
            query, {"$set": {"status": "picked_up", "delivery_otp_hash": digest,
                             "otp_attempts": 0, "otp_locked": False, "updated_at": now},
                    "$push": {"status_history": {"status": "picked_up", "at": now,
                                                  "by_user_id": user["_id"], "by_role": "partner"}}},
            session=session,
        )
        if not updated.modified_count:
            raise HTTPException(409, "Order status changed")
        await queue_delivery_code(order, customer_user, otp, session=session)
        await notify(order["customer_id"], "Your order is on the way",
                     f"Order {order['order_no']} is picked up. The delivery code is on the order page.", session=session)
        return {"status": "picked_up"}

    return await atomic(work)

@partner.post("/orders/{order_id}/deliver")
async def partner_deliver(order_id: str, payload: DeliveryInput, user: dict = Depends(require_role("partner"))):
    db = get_db(); order = await db.orders.find_one({"_id": oid(order_id), "partner_id": user["_id"], "status": "picked_up"})
    if not order: raise HTTPException(409, "This order is not assigned to you")
    current_hash = order.get("delivery_otp_hash")
    if not current_hash or order.get("otp_locked") or order.get("otp_attempts", 0) >= 5:
        raise HTTPException(409, "Delivery verification is paused. Ask the admin for a fresh code.")
    # Use the specific code generation read at the start of this request. A
    # reissue invalidates both stale success and stale failed-attempt writes.
    verification_query = {"_id": order["_id"], "partner_id": user["_id"], "status": "picked_up",
                          "delivery_otp_hash": current_hash, "otp_attempts": {"$lt": 5},
                          "otp_locked": {"$ne": True}}
    valid = secrets.compare_digest(hashlib.sha256(payload.otp.encode()).hexdigest(), current_hash)
    if not valid:
        from app.admin_operations import atomic

        async def fail_attempt(session):
            failed = await db.orders.find_one_and_update(
                verification_query,
                [{"$set": {"otp_attempts": {"$add": ["$otp_attempts", 1]}, "updated_at": utcnow()}},
                 {"$set": {"otp_locked": {"$gte": ["$otp_attempts", 5]}}}],
                return_document=ReturnDocument.AFTER, session=session,
            )
            if not failed:
                raise HTTPException(409, "Delivery verification changed. Refresh the order and use the current code.")
            if failed["otp_locked"]:
                admin_user = await db.users.find_one({"role": "admin", "status": "active"}, {"_id": 1}, session=session)
                if admin_user:
                    await db.notifications.insert_one(new_doc(user_id=admin_user["_id"], type="otp_failed",
                        order_id=order["_id"], title="Delivery verification paused",
                        body=f"Five incorrect codes entered for order {order['order_no']}.",
                        read=False, alert_status="open"), session=session)

        # Commit the attempt before returning an incorrect-code error.
        await atomic(fail_attempt)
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
        photo_id = await AsyncGridFSBucket(db).upload_from_stream(f"drop-{secrets.token_hex(12)}.jpg", raw, metadata={"kind": "drop_photo", "owner_id": user["_id"], "private": True})
    now = utcnow()
    updated = await db.orders.update_one(verification_query, {"$set": {"status": "delivered", "drop_photo_file_id": photo_id, "drop_location": {"type": "Point", "coordinates": [payload.longitude, payload.latitude]}, "updated_at": now}, "$push": {"status_history": {"status": "delivered", "at": now, "by_user_id": user["_id"], "by_role": "partner"}}})
    if not updated.modified_count:
        # This request lost a race or used a replaced code. Discard only the
        # proof uploaded by this failed request, never another delivery's file.
        if photo_id is not None:
            try:
                await AsyncGridFSBucket(db).delete(photo_id)
            except Exception:
                logging.getLogger(__name__).exception("Unable to clean up unlinked delivery proof %s", photo_id)
        raise HTTPException(409, "Order or delivery code changed. Refresh and use the current code.")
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
    from app.admin_finance import submit_legacy_deposit
    return await submit_legacy_deposit(payload, user)


async def admin_upsert(collection: str, payload: dict, user: dict, object_id: str | None = None):
    from app.admin_security import validate_catalog_write
    validate_catalog_write(payload)
    from app.admin_operations import atomic, audit
    db = get_db(); values = dict(payload)
    values.pop("_id", None); values.pop("created_at", None); values.pop("updated_at", None)
    async def work(session):
        now = utcnow()
        if object_id:
            key = oid(object_id)
            before = await db[collection].find_one({"_id": key}, session=session)
            if not before: raise HTTPException(404, f"{collection[:-1]} not found")
            if collection == "menu_items" and before.get("deleted"):
                raise HTTPException(409, "Archived meals cannot be edited.")
            await db[collection].update_one({"_id": key}, {"$set": {**values, "updated_at": now}}, session=session)
        else:
            before = None
            key = (await db[collection].insert_one(new_doc(**values), session=session)).inserted_id
        await audit(db, session, user, f"{collection}.{'update' if object_id else 'create'}", collection, key,
                    redact(before), redact(values), "Catalogue update")
        return document(await db[collection].find_one({"_id": key}, session=session))
    try:
        return await atomic(work)
    except OperationFailure as exc:
        if exc.code == 121:
            raise HTTPException(422, "Catalogue fields do not match the existing schema.")
        raise


@admin.get("/db/explorer")
async def db_explorer():
    db = get_db(); result = []
    for name in await db.list_collection_names():
        coll = db[name]
        sample = await coll.find_one({}, CATALOG_SAMPLE[name]) if name in CATALOG_SAMPLE else None
        result.append({"name": name, "count": await coll.count_documents({}), "indexes": document(await coll.index_information()), "sample": document(sample)})
    return {"database": settings.db_name, "collections": result}


@admin.get("/menu-items")
async def admin_menu_items(restaurant_name: str | None = None):
    query = {"restaurant_name": restaurant_name} if restaurant_name else {}
    return document(await get_db().menu_items.find(query).limit(1000).to_list(1000))


@admin.post("/menu-items", status_code=201)
async def create_menu_item(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_security import validate_catalog_write
    validate_catalog_write(payload)
    values = dict(payload)
    values["restaurant_name"] = str(values.get("restaurant_name") or "").strip()
    if "item_ids" in values:
        values["item_ids"] = [oid(str(value)) for value in values["item_ids"]]
    values["category_ids"] = [oid(str(value)) for value in values.get("category_ids", [])]
    if "cuisine_id" in values and values["cuisine_id"] is not None: values["cuisine_id"] = oid(str(values["cuisine_id"]))
    if values.get("price_paise", 0) < 1: raise HTTPException(422, "Price must be positive paise")
    return await admin_upsert("menu_items", values, user)


@admin.patch("/menu-items/{item_id}")
async def update_menu_item(item_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_security import validate_catalog_write
    validate_catalog_write(payload)
    if "item_ids" in payload:
        payload["item_ids"] = [oid(str(value)) for value in payload["item_ids"]]
    if "category_ids" in payload:
        payload["category_ids"] = [oid(str(value)) for value in payload["category_ids"]]
    if "cuisine_id" in payload and payload["cuisine_id"] is not None: payload["cuisine_id"] = oid(str(payload["cuisine_id"]))
    return await admin_upsert("menu_items", payload, user, item_id)


@admin.delete("/menu-items/{item_id}")
async def soft_delete_menu_item(item_id: str, user: dict = Depends(require_role("admin"))):
    result = await get_db().menu_items.update_one({"_id": oid(item_id)}, {"$set": {"deleted": True, "updated_at": utcnow()}})
    if not result.matched_count: raise HTTPException(404, "Dish not found")
    await record_audit(user, "menu_items.soft_delete", "menu_items", oid(item_id))
    return {"ok": True}


@admin.post("/catalog/{collection}", status_code=201)
async def create_catalog(collection: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_security import validate_catalog_write
    validate_catalog_write(payload)
    if collection == "combos":
        members = [oid(value) for value in payload.get("item_ids", [])]
        dishes = await get_db().menu_items.find({"_id": {"$in": members}, "item_type": {"$ne":"combo"}, "deleted":{"$ne":True}}).to_list(None)
        if not members or len(dishes) != len(set(members)):
            raise HTTPException(422, "Choose existing meals for the combo")
        food_type = max((d["food_type"] for d in dishes), key=["veg","egg","non_veg"].index)
        return await create_menu_item({**payload, "item_type":"combo", "item_ids":members,
            "restaurant_name":payload.get("restaurant_name") or dishes[0]["restaurant_name"], "food_type":food_type,
            "price_paise":payload.get("combo_price_paise",0), "in_stock":payload.get("active",True)}, user)
    if collection not in {"cuisines", "categories"}: raise HTTPException(404, "Unsupported catalogue")
    return await admin_upsert(collection, payload, user)


@admin.get("/orders")
async def admin_orders(status: str | None = None):
    query = {"status": status} if status else {}
    db = get_db()
    orders = await db.orders.find(query, ORDER_SUMMARY).sort("created_at", -1).limit(200).to_list(200)
    # One batched lookup for the names on this page. This is an admin-only
    # response projection; no new fields are stored on order documents.
    partner_ids = {order["partner_id"] for order in orders
                   if isinstance(order.get("partner_id"), ObjectId)}
    names = {}
    if partner_ids:
        partners = await db.users.find(
            {"_id": {"$in": list(partner_ids)}, "role": "partner"},
            {"name": 1},
        ).to_list(None)
        names = {person["_id"]: person.get("name") for person in partners}
    for order in orders:
        partner_id = order.get("partner_id")
        order["assigned_partner"] = (
            {"id": partner_id, "name": names.get(partner_id)}
            if partner_id is not None else None
        )
    return document(redact(orders))


@admin.post("/orders/{order_id}/{action}")
async def admin_order_action(order_id: str, action: str, payload: StatusInput = Body(default=StatusInput()), user: dict = Depends(require_role("admin"))):
    if action == "cancel":
        from app.admin_operations import cancel_order
        return await cancel_order(order_id, payload.reason, user)
    from app.admin_operations import atomic, audit
    db = get_db(); oid_value = oid(order_id)
    allowed = {"accept": ("placed", "accepted"), "preparing": ("accepted", "preparing"), "ready": ("preparing", "ready")}
    if action not in allowed: raise HTTPException(404, "Unknown order action")
    old, new = allowed[action]
    async def work(session):
        order = await db.orders.find_one({"_id": oid_value}, session=session)
        if not order or order["status"] != old: raise HTTPException(409, "Order cannot make that status move")
        now = utcnow(); update = {"status": new, "updated_at": now}
        query = {"_id": oid_value, "status": old}
        if action == "accept":
            update["prep_time_min"] = payload.prep_time_min
            query["$or"] = [{"accept_by": {"$exists": False}}, {"accept_by": {"$gt": now}}]
        result = await db.orders.update_one(query, {"$set": update, "$push": {"status_history": {
            "status": new, "at": now, "by_user_id": user["_id"], "by_role": "admin"}}}, session=session)
        if not result.modified_count:
            raise HTTPException(409, "Order changed or its acceptance deadline passed. Refresh the order.")
        after = {"status": new}
        if action == "accept":
            after["prep_time_min"] = payload.prep_time_min
        await audit(db, session, user, f"orders.{action}", "orders", oid_value,
                    {"status": old}, after, f"Order marked {new}")
        await notify(order["customer_id"], f"Order {new}", f"Your order is now {new}.", session=session)
        return {"status": new}
    return await atomic(work)


@admin.get("/users")
async def admin_users(role: str | None = None):
    query = {"role": role} if role else {}
    docs = await get_db().users.find(query, USER_SUMMARY).limit(500).to_list(500)
    return document(redact(docs))


@admin.post("/users/{user_id}/{action}")
async def admin_user_action(user_id: str, action: str, payload: dict = Body(default={}), user: dict = Depends(require_role("admin"))):
    from app.admin_operations import account_decision
    return await account_decision(user_id, action, payload.get("reason"), user)

@admin.post("/wallet/adjust")
async def wallet_adjust(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_operations import WalletInput, adjust_wallet
    try:
        request = WalletInput.model_validate(payload)
    except ValueError:
        raise HTTPException(422, "Wallet amount, user, reason and a unique retry key are required.")
    return await adjust_wallet(request, user)

@admin.get("/cash")
async def admin_cash():
    return document(await get_db().cash_ledger.find({"type": "deposit", "status": "pending"}).sort("created_at", 1).to_list(500))


@admin.post("/cash/{entry_id}/mismatch")
async def flag_deposit(entry_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_operations import ReasonInput
    from app.admin_finance import deposit_decision
    try:
        request = ReasonInput.model_validate(payload)
    except ValueError:
        raise HTTPException(422, "A mismatch reason is required.")
    return await deposit_decision(entry_id, "mismatch", request, user)


@admin.post("/cash/{entry_id}/confirm")
async def confirm_deposit(entry_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_finance import DepositConfirmation, deposit_decision
    try:
        request = DepositConfirmation.model_validate(payload)
    except ValueError:
        raise HTTPException(422, "Verified amount, reviewed reference and reason are required.")
    return await deposit_decision(entry_id, "confirm", request, user)


@admin.post("/cash/{entry_id}/correct")
async def correct_deposit(entry_id: str, payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_finance import DepositCorrection, deposit_decision
    try:
        request = DepositCorrection.model_validate(payload)
    except ValueError:
        raise HTTPException(422, "Reviewed reference, corrected reference and reason are required.")
    return await deposit_decision(entry_id, "correct", request, user)


@router.post("/partner/cash/deposit")
async def partner_deposit_alias(payload: dict = Body(...), user: dict = Depends(require_role("partner"))):
    return await partner_cash_deposit(payload, user)


@admin.get("/complaints")
async def admin_complaints(status: str | None = None):
    query = {"status": status} if status else {}
    return document(await get_db().complaints.find(query).sort("created_at", -1).limit(300).to_list(300))


@admin.post("/complaints/{complaint_id}/decide")
async def decide_complaint(complaint_id: str, payload: DecisionInput, user: dict = Depends(require_role("admin"))):
    if payload.action == "refund":
        from app.admin_operations import RefundInput, refund_complaint
        try:
            request = RefundInput(amount_paise=payload.refund_paise, reason=payload.note)
        except ValueError:
            raise HTTPException(422, "A positive amount and refund reason are required.")
        return await refund_complaint(complaint_id, request, user)
    from app.admin_support import decide_nonfinancial
    if payload.refund_paise != 0:
        raise HTTPException(422, "Non-financial decisions cannot include a refund amount.")
    return await decide_nonfinancial(complaint_id, payload.action, payload.note, user)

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
    from app.admin_media import moderate
    from app.admin_operations import ReasonInput
    if kind not in ("food", "partner"):
        raise HTTPException(422, "Select a valid review kind.")
    try:
        reason = ReasonInput.model_validate(payload)
    except ValueError:
        raise HTTPException(422, "A moderation reason is required.")
    return await moderate(order_id, kind, "hide", reason, user)

@customer.get("/fake-inbox")
async def customer_fake_inbox(user: dict = Depends(require_role("customer"))):
    if not user.get("email"):
        return []
    messages = await get_db().fake_outbox.find({"to": user["email"], "mailbox_hash": {"$exists": False}}).sort("created_at", -1).limit(100).to_list(100)
    for message in messages:
        if message.get("encrypted"): message["body"] = reveal_text(message["body"])
    return document(messages)


@admin.get("/settings")
async def read_settings():
    result = await get_db().settings.find_one({"_id": "platform"})
    return document(redact(result or {"_id": "platform"}))


@admin.patch("/settings")
async def update_settings(payload: dict = Body(...), user: dict = Depends(require_role("admin"))):
    from app.admin_settings import update_platform_settings
    return await update_platform_settings(payload, user)


@admin.get("/alerts")
async def admin_alerts():
    return document(await get_db().notifications.find({"alert_status": "open"}).sort("created_at", -1).limit(300).to_list(300))


@admin.get("/audit-logs")
async def admin_audit_logs():
    return document(redact(await get_db().audit_logs.find({}).sort("created_at", -1).limit(500).to_list(500)))


@admin.get("/fake-outbox")
async def admin_outbox():
    messages = await get_db().fake_outbox.find({}, OUTBOX_SUMMARY).sort("created_at", -1).limit(300).to_list(300)
    for message in messages:
        message["body"] = "Encrypted message; intended recipient can view it in their demo inbox." if message.get("encrypted") else "Message content hidden from administrators."
    return document(messages)


@admin.post("/files", status_code=201)
async def upload_file(file: UploadFile = File(...), user: dict = Depends(require_role("admin"))):
    content_type = file.content_type or ""
    if content_type not in {"image/jpeg", "image/png", "application/pdf"}: raise HTTPException(415, "Only JPG, PNG, or PDF files are accepted")
    data = await file.read(5 * 1024 * 1024 + 1)
    if not data or len(data) > 5 * 1024 * 1024: raise HTTPException(413, "File must be between 1 byte and 5 MB")
    from app.admin_media import identify
    mime, _ = identify(data)
    if mime != content_type: raise HTTPException(415, "File content does not match its declared type")
    bucket = AsyncGridFSBucket(get_db())
    file_id = await bucket.upload_from_stream(f"{secrets.token_hex(16)}", data, metadata={"kind": "admin_upload", "owner_id": user["_id"], "private": content_type == "application/pdf"})
    await record_audit(user, "files.upload", "files", file_id)
    return {"file_id": str(file_id), "content_type": content_type, "length": len(data)}


router.include_router(email_router)
router.include_router(browse)
router.include_router(customer)
router.include_router(partner)
router.include_router(admin)

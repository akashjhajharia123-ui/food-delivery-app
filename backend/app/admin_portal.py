"""Admin-only extensions. No collection or validator changes."""
import asyncio
from datetime import timedelta, timezone
from typing import Literal
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from pymongo.errors import DuplicateKeyError
from app.core.deps import require_role
from app.core.responses import EnvelopeRoute
from app.core.serialization import document
from app.customer_review import register_customer_routes
from app.admin_finance import register_finance_routes
from app.admin_support import register_support_routes
from app.admin_settings import register_settings_routes
from app.admin_security import register_audit_routes
from app.db.mongo import get_db
from app.partner_review import approval_issues, inspect_partner_documents
from app.routers import oid, utcnow, new_doc, record_audit

portal = APIRouter(prefix="/admin/portal", dependencies=[Depends(require_role("admin"))], route_class=EnvelopeRoute)

@portal.get("/overview")
async def overview():
    db = get_db()
    queries = [
        ("placed", db.orders, {"status":"placed"}),
        ("active_orders", db.orders, {"status":{"$in":["accepted","preparing","ready","picked_up"]}}),
        ("delivered", db.orders, {"status":"delivered"}),
        ("partners_pending", db.users, {"role":"partner","status":"pending"}),
        ("customers", db.users, {"role":"customer"}),
        ("meals", db.menu_items, {"deleted":{"$ne":True}}),
        ("sold_out", db.menu_items, {"deleted":{"$ne":True},"in_stock":False}),
        ("complaints", db.complaints, {"status":"open"}),
        ("deposits", db.cash_ledger, {"type":"deposit","status":"pending"}),
    ]
    counts = await asyncio.gather(*(col.count_documents(query) for _, col, query in queries))
    recent = await db.orders.find({}, {"order_no":1,"status":1,"bill.total_paise":1,"created_at":1}).sort("created_at",-1).limit(8).to_list(8)
    return {"counts":dict(zip((k for k,_,_ in queries), counts)), "recent_orders":document(recent)}


# Reporting follows Bitezy's Indian business calendar, while MongoDB stores UTC.
REPORTING_TZ = timezone(timedelta(hours=5, minutes=30))
LIVE_STATUSES = ("placed", "accepted", "preparing", "ready", "picked_up")


async def daily_totals(collection, pipeline, timestamp, amount=None):
    group = {
        "_id": {"$dateToString": {
            "format": "%Y-%m-%d", "date": timestamp, "timezone": "+05:30",
        }},
        "count": {"$sum": 1},
    }
    if amount is not None:
        group["amount_paise"] = {"$sum": amount}
    cursor = await collection.aggregate([*pipeline, {"$group": group}])
    return await cursor.to_list(None)


def terminal_order_events(status, time_range):
    # Find orders whose final state matches, then count their latest transition
    # once, even if a status-history entry was accidentally repeated.
    return [
        {"$match": {"status": status, "status_history": {
            "$elemMatch": {"status": status, "at": time_range},
        }}},
        {"$unwind": "$status_history"},
        {"$match": {"status_history.status": status}},
        {"$group": {
            "_id": "$_id", "at": {"$max": "$status_history.at"},
            "bill_paise": {"$first": "$bill.total_paise"},
        }},
        {"$match": {"at": time_range}},
    ]


@portal.get("/metrics")
async def dashboard_metrics(period: Literal["today", "7d", "30d"] = "7d"):
    """Read-only reports; amounts are integer paise, not net revenue."""
    db = get_db()
    now = utcnow()
    days = {"today": 1, "7d": 7, "30d": 30}[period]
    local_midnight = now.astimezone(REPORTING_TZ).replace(
        hour=0, minute=0, second=0, microsecond=0,
    )
    start = local_midnight - timedelta(days=days - 1)
    time_range = {"$gte": start.astimezone(timezone.utc), "$lt": now}
    placed, delivered, cancelled, refunds, live = await asyncio.gather(
        daily_totals(db.orders, [{"$match": {"created_at": time_range}}], "$created_at"),
        daily_totals(db.orders, terminal_order_events("delivered", time_range),
                     "$at", "$bill_paise"),
        daily_totals(db.orders, terminal_order_events("cancelled", time_range), "$at"),
        daily_totals(db.wallet_transactions, [{"$match": {
            "created_at": time_range, "type": "credit", "reason": "refund",
        }}], "$created_at", "$amount_paise"),
        asyncio.gather(*(db.orders.count_documents({"status": status})
                         for status in LIVE_STATUSES)),
    )

    daily = {
        (start.date() + timedelta(days=offset)).isoformat(): {
            "orders_placed": 0, "orders_delivered": 0, "orders_cancelled": 0,
            "delivered_billings_paise": 0, "refund_count": 0, "refunds_paise": 0,
        } for offset in range(days)
    }
    for rows, count_key, amount_key in (
        (placed, "orders_placed", None),
        (delivered, "orders_delivered", "delivered_billings_paise"),
        (cancelled, "orders_cancelled", None),
        (refunds, "refund_count", "refunds_paise"),
    ):
        for row in rows:
            bucket = daily[row["_id"]]
            bucket[count_key] = row["count"]
            if amount_key:
                bucket[amount_key] = row["amount_paise"]

    totals = {key: sum(day[key] for day in daily.values())
              for key in next(iter(daily.values()))}
    count = totals["orders_delivered"]
    totals["average_delivered_bill_paise"] = (
        totals["delivered_billings_paise"] // count if count else 0
    )
    return document({
        "period": period, "timezone": "Asia/Kolkata",
        "from": start, "as_of": now,
        "live_orders": dict(zip(LIVE_STATUSES, live)),
        "totals": totals,
        "daily": [{"date": date, **values} for date, values in daily.items()],
    })


@portal.get("/partners/{partner_id}")
async def partner_review_detail(partner_id: str, actor: dict = Depends(require_role("admin"))):
    """Review a partner's current application and real, all-time activity."""
    db, target = get_db(), oid(partner_id)
    account = await db.users.find_one({
        "_id": target, "role": "partner", "deleted_at": {"$exists": False},
    }, {"name": 1, "email": 1, "phone": 1, "status": 1, "partner": 1,
        "block_reason": 1, "created_at": 1, "updated_at": 1})
    if not account:
        raise HTTPException(404, "Partner not found.")
    active_query = {"partner_id": target, "status": {"$in": ["placed", "accepted", "preparing", "ready", "picked_up"]}}

    async def aggregate_rows(collection, pipeline):
        cursor = await collection.aggregate(pipeline)
        return await cursor.to_list(None)

    docs, active_count, active, delivered, cancelled, ratings, earnings, pending, mismatch, history = await asyncio.gather(
        inspect_partner_documents(db, account, actor["_id"]),
        db.orders.count_documents(active_query),
        db.orders.find(active_query, {"order_no": 1, "status": 1, "created_at": 1})
          .sort("created_at", -1).limit(25).to_list(25),
        db.orders.count_documents({"partner_id": target, "status": "delivered"}),
        db.orders.count_documents({"partner_id": target, "status": "cancelled"}),
        aggregate_rows(db.orders, [
            {"$match": {"partner_id": target, "status": "delivered", "partner_review.hidden": {"$ne": True},
                        "partner_review.stars": {"$gte": 1, "$lte": 5}}},
            {"$group": {"_id": None, "average": {"$avg": "$partner_review.stars"}, "count": {"$sum": 1}}},
        ]),
        aggregate_rows(db.partner_earnings, [
            {"$match": {"partner_id": target}},
            {"$group": {"_id": None, "total": {"$sum": "$total_paise"}, "count": {"$sum": 1}}},
        ]),
        db.cash_ledger.count_documents({"partner_id": target, "type": "deposit", "status": "pending"}),
        db.cash_ledger.count_documents({"partner_id": target, "type": "deposit", "status": "mismatch"}),
        db.audit_logs.find(
            {"target.type": "users", "target.id": target,
             "action": {"$in": ["users.approve", "users.reject", "users.reopen", "users.block", "users.unblock"]}},
            {"action": 1, "reason": 1, "created_at": 1, "before.status": 1, "after.status": 1},
        ).sort("created_at", -1).limit(20).to_list(20),
    )
    details = account.get("partner", {})
    issues = approval_issues(account, docs)
    return document({
        "account": {key: account[key] for key in ("_id", "name", "email", "phone", "status", "created_at",
                                                 "updated_at", "block_reason") if key in account},
        "profile": {key: details[key] for key in ("vehicle", "vehicle_available", "date_of_birth", "online",
                                                 "rejection_reason", "cash_in_hand_paise") if key in details},
        "documents": docs, "approval_issues": issues,
        "can_approve": account["status"] == "pending" and not issues,
        "active_deliveries": active, "active_count": active_count,
        "performance": {
            "delivered": delivered, "cancelled_while_assigned": cancelled,
            "rating_average": round(ratings[0]["average"], 2) if ratings else None,
            "rating_count": ratings[0]["count"] if ratings else 0,
            "recorded_earnings_paise": earnings[0]["total"] if earnings else 0,
            "earning_records": earnings[0]["count"] if earnings else 0,
            "cash_in_hand_paise": details.get("cash_in_hand_paise", 0),
            "pending_deposits": pending, "mismatched_deposits": mismatch,
        },
        "action_history": history,
    })


@portal.get("/catalog")
async def catalog():
    db = get_db()
    cats, cuisines = await asyncio.gather(db.categories.find({}).sort("order",1).to_list(1000), db.cuisines.find({}).sort("name",1).to_list(1000))
    return document({"categories":cats,"cuisines":cuisines})

class CatalogInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=100)
    hidden: bool = False
    order: int = Field(default=0, ge=0)

async def save_catalog(collection, payload, actor, target=None):
    db = get_db()
    values = {"name":payload.name.strip(), "hidden":payload.hidden}
    if not values["name"]: raise HTTPException(422,"Enter a name.")
    if collection == "categories": values["order"]=payload.order
    key = oid(target) if target else None
    before = await db[collection].find_one({"_id":key}) if key else None
    if key and not before: raise HTTPException(404,"Catalogue item not found.")
    try:
        if key:
            await db[collection].update_one({"_id":key},{"$set":{**values,"updated_at":utcnow()}})
        else:
            key = (await db[collection].insert_one(new_doc(**values))).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409,"This name already exists.")
    await record_audit(actor, f"{collection}.{'update' if target else 'create'}", collection, key, before=document(before), after=document(values))
    return document(await db[collection].find_one({"_id":key}))

@portal.post("/catalog/{collection}")
async def new_catalog(collection: Literal["categories","cuisines"], payload: CatalogInput, actor:dict=Depends(require_role("admin"))):
    return await save_catalog(collection,payload,actor)

@portal.patch("/catalog/{collection}/{target}")
async def edit_catalog(collection: Literal["categories","cuisines"], target:str, payload: CatalogInput, actor:dict=Depends(require_role("admin"))):
    return await save_catalog(collection,payload,actor,target)

class Extra(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=100)
    extra_paise: int = Field(ge=0)

class OptionGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=100)
    required: bool = False
    choices: list[Extra] = Field(min_length=1,max_length=30)

class MealInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=120)
    restaurant_name: str = Field(min_length=1,max_length=120)
    description: str = Field(default="",max_length=1500)
    price_paise: int = Field(ge=1,le=10000000)
    food_type: Literal["veg","egg","non_veg"] = "veg"
    item_type: Literal["meal","combo"] = "meal"
    category_ids: list[str] = Field(default_factory=list,max_length=30)
    cuisine_id: str | None = None
    item_ids: list[str] = Field(default_factory=list,max_length=20)
    in_stock: bool = True
    option_groups: list[OptionGroup] = Field(default_factory=list,max_length=20)
    add_ons: list[Extra] = Field(default_factory=list,max_length=30)

async def save_meal(payload, actor, target=None):
    db = get_db()
    key = oid(target) if target else None
    before = await db.menu_items.find_one({"_id":key,"deleted":{"$ne":True}}) if key else None
    if key and not before: raise HTTPException(404,"Meal not found.")
    values = payload.model_dump(exclude={"item_ids","cuisine_id","category_ids"})
    values["name"]=payload.name.strip()
    values["restaurant_name"]=payload.restaurant_name.strip()
    if not values["name"] or not values["restaurant_name"]: raise HTTPException(422,"Name and label are required.")
    if before and before.get("item_type","meal") != payload.item_type: raise HTTPException(409,"Create a new item to change meal/combo type.")
    categories = list(dict.fromkeys(oid(x) for x in payload.category_ids))
    if await db.categories.count_documents({"_id":{"$in":categories}}) != len(categories):
        raise HTTPException(422,"Choose existing categories.")
    values["category_ids"]=categories
    unset = {}
    if payload.cuisine_id:
        cid=oid(payload.cuisine_id)
        if not await db.cuisines.find_one({"_id":cid}): raise HTTPException(422,"Choose an existing cuisine.")
        values["cuisine_id"]=cid
    else: unset["cuisine_id"]=""
    if payload.item_type=="combo":
        parts=[oid(x) for x in payload.item_ids]
        if not parts or len(parts)!=len(set(parts)) or key in parts: raise HTTPException(422,"Choose distinct component meals.")
        members=await db.menu_items.find({"_id":{"$in":parts},"item_type":{"$ne":"combo"},"deleted":{"$ne":True}}).to_list(len(parts))
        if len(members)!=len(parts): raise HTTPException(422,"Choose existing individual meals.")
        values["item_ids"]=parts
        values["food_type"]=max((m["food_type"] for m in members), key=["veg","egg","non_veg"].index)
    else: unset["item_ids"]=""
    if key:
        changes={"$set":{**values,"updated_at":utcnow()}}
        if unset: changes["$unset"]=unset
        await db.menu_items.update_one({"_id":key},changes)
    else: key=(await db.menu_items.insert_one(new_doc(**values,deleted=False))).inserted_id
    await record_audit(actor,"menu_items.update" if target else "menu_items.create","menu_items",key,before=document(before),after=document(values))
    return document(await db.menu_items.find_one({"_id":key}))

@portal.post("/meals")
async def new_meal(payload: MealInput, actor:dict=Depends(require_role("admin"))):
    return await save_meal(payload,actor)

@portal.patch("/meals/{target}")
async def edit_meal(target:str, payload: MealInput, actor:dict=Depends(require_role("admin"))):
    return await save_meal(payload,actor,target)

@portal.get("/finance")
async def finance():
    db = get_db()
    wallets, deposits, earnings = await asyncio.gather(
        db.wallet_transactions.find({}).sort("created_at",-1).limit(100).to_list(100),
        db.cash_ledger.find({"type":"deposit"}).sort("created_at",-1).limit(100).to_list(100),
        db.partner_earnings.find({}).sort("created_at",-1).limit(100).to_list(100))
    return document({"wallets":wallets,"deposits":deposits,"earnings":earnings})

@portal.get("/requests")
async def requests():
    return document(await get_db().data_requests.find({}).sort("created_at",-1).limit(100).to_list(100))


# Customer review routes inherit the portal's existing admin-only dependency.
register_customer_routes(portal)

register_finance_routes(portal)

register_support_routes(portal)

register_settings_routes(portal)

register_audit_routes(portal)

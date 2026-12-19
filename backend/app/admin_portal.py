"""Admin-only extensions. No collection or validator changes."""
import asyncio
from typing import Literal
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from pymongo.errors import DuplicateKeyError
from app.core.deps import require_role
from app.core.responses import EnvelopeRoute
from app.core.serialization import document
from app.db.mongo import get_db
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

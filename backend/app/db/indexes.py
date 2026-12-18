"""Idempotent collection, validator, and index setup for the food_delivery MVP."""
import asyncio

from pymongo import ASCENDING, DESCENDING, GEOSPHERE, TEXT
from pymongo.errors import CollectionInvalid, OperationFailure

from app.db import mongo
from app.db.mongo import close, connect, get_db


from app.db.design import SHAPES

COLLECTIONS = list(SHAPES)
VALIDATORS = {name: {"$jsonSchema": shape} for name, shape in SHAPES.items()}
RETIRED = ("restaurants", "deals", "coupons", "coupon_uses", "zones", "password_resets", "combos", "reviews", "refund_requests", "alerts")

INDEXES = {
    "otp_codes": [([("phone", 1), ("purpose", 1)], {"unique": True}),
                  ([("verification_id", 1)], {"unique": True}),
                  ([("delete_at", 1)], {"expireAfterSeconds": 0})],
    "rate_limits": [([("delete_at", 1)], {"expireAfterSeconds": 0})],
    "users": [
        ([(field, ASCENDING)], {"name": f"unique_{field}_when_present", "unique": True,
                                "partialFilterExpression": {field: {"$type": "string"}}})
        for field in ("email", "phone")
    ] + [([ ("role", ASCENDING), ("status", ASCENDING)], {}), ([ ("partner.last_location", GEOSPHERE)], {"sparse": True})],
    "menu_items": [([ ("category_ids", ASCENDING)], {}), ([ ("name", TEXT), ("description", TEXT)], {})],
    "cuisines": [([("name", ASCENDING)], {"unique": True})],
    "categories": [([("name", ASCENDING)], {"unique": True})],
    "carts": [([("user_id", ASCENDING)], {"unique": True, "sparse": True}), ([ ("guest_id", ASCENDING)], {"unique": True, "sparse": True}), ([ ("updated_at", ASCENDING)], {"expireAfterSeconds": 604800})],
    "orders": [([("order_no", ASCENDING)], {"unique": True}), ([ ("customer_id", ASCENDING), ("created_at", DESCENDING)], {}), ([ ("status", ASCENDING)], {}), ([ ("partner_id", ASCENDING), ("status", ASCENDING)], {})],
    "wallet_transactions": [([("idempotency_key", ASCENDING)], {"unique": True}), ([ ("user_id", ASCENDING), ("created_at", DESCENDING)], {})],
    "cash_ledger": [([ ("partner_id", ASCENDING), ("created_at", DESCENDING)], {})],
    "partner_earnings": [([("order_id", ASCENDING)], {"unique": True})],
    "complaints": [([("ticket_no", ASCENDING)], {"unique": True}), ([ ("order_id", ASCENDING)], {})],
    "notifications": [([("user_id", ASCENDING), ("created_at", DESCENDING)], {}), ([ ("created_at", ASCENDING)], {"expireAfterSeconds": 7776000})],
    "fake_outbox": [([("delete_at", 1)], {"expireAfterSeconds": 0}), ([("created_at", ASCENDING)], {"expireAfterSeconds": 604800})],
    "audit_logs": [([("actor_id", ASCENDING), ("created_at", DESCENDING)], {})],
    "data_requests": [([("user_id", ASCENDING), ("status", ASCENDING)], {})],
    "files": [([("metadata.owner_id", ASCENDING), ("metadata.kind", ASCENDING)], {})],
}


INDEXES["users"].append(([("role", 1)], {"unique": True, "partialFilterExpression": {"role": "admin"}}))
INDEXES["users"].append(([("password_reset.token_hash", 1)], {"unique": True, "sparse": True}))
INDEXES["menu_items"].append(([("in_stock", 1), ("food_type", 1), ("cuisine_id", 1), ("price_paise", 1)], {}))
INDEXES["orders"].append(([("status", 1), ("accept_by", 1)], {}))
INDEXES["cash_ledger"].append(([("order_id", 1)], {"unique": True, "partialFilterExpression": {"type": "collect"}}))

async def ensure_collection(database, name: str) -> None:
    try:
        await database.create_collection(name, validator=VALIDATORS[name], validationLevel="strict")
    except CollectionInvalid:
        await database.command({"collMod": name, "validator": VALIDATORS[name], "validationLevel": "strict", "validationAction": "error"})
    except OperationFailure as exc:
        if exc.code != 48:
            raise
        await database.command({"collMod": name, "validator": VALIDATORS[name], "validationLevel": "strict", "validationAction": "error"})
    for keys, options in INDEXES.get(name, []):
        await database[name].create_index(keys, **options)
    if name == "users":
        # Replace the old constraint only after the new unique indexes exist.
        old = (await database[name].index_information()).get("email_1", {})
        if old.get("unique") and old.get("key") == [("email", 1)]:
            await database[name].drop_index("email_1")


async def setup() -> None:
    if mongo.db is None:
        await connect()
    database = get_db()
    existing = set(await database.list_collection_names())
    retired = existing.intersection(RETIRED)
    for name in retired:
        if await database[name].find_one({}, {"_id": 1}):
            raise RuntimeError(f"Preserve and migrate existing {name} data before retiring the collection.")
    for name in COLLECTIONS:
        if name in existing and await database[name].find_one({"$nor": [VALIDATORS[name]]}, {"_id": 1}):
            raise RuntimeError(f"Existing {name} documents need migration before applying the new schema.")
    for name in COLLECTIONS:
        await ensure_collection(database, name)
    for name in retired:
        await database.drop_collection(name)


async def main() -> None:
    try:
        await setup()
    finally:
        await close()
    print(f"Created or verified {len(COLLECTIONS)} logical collections and indexes.")


if __name__ == "__main__":
    asyncio.run(main())

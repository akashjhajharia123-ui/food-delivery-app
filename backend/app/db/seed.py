"""Load sample data for local development: `python -m app.db.seed`.

Safe to run many times: it updates existing sample records instead of adding copies.
It creates the admin only when ADMIN_EMAIL and ADMIN_PASSWORD are set in .env.
"""
import asyncio
from datetime import datetime, timezone

from app.core.config import settings
from app.core.security import hash_password
from app.db.mongo import close, connect, get_db

PICKUP = {"line": "Bitezy kitchen, Hiranandani Gardens, Powai, Mumbai 400076", "label": "Pickup point",
          "location": {"type": "Point", "coordinates": [72.9081, 19.1176]}}

CUISINES = ["North Indian", "South Indian", "Italian", "Chinese", "Fast food"]
CATEGORIES = ["Pizza", "Biryani", "Burger", "Dosa", "Noodles", "Desserts"]

# (name, restaurant label, cuisine, category, price in paise, food type, in stock)
MEALS = [
    ("Margherita Pizza", "Basil & Brick", "Italian", "Pizza", 24900, "veg", True),
    ("Paneer Tikka Pizza", "Basil & Brick", "Italian", "Pizza", 29900, "veg", True),
    ("Chicken Biryani", "Dum House", "North Indian", "Biryani", 29900, "non_veg", True),
    ("Veg Dum Biryani", "Dum House", "North Indian", "Biryani", 23900, "veg", True),
    ("Classic Cheeseburger", "The Bun Club", "Fast food", "Burger", 18900, "non_veg", True),
    ("Aloo Tikki Burger", "The Bun Club", "Fast food", "Burger", 11900, "veg", True),
    ("Masala Dosa", "South Express", "South Indian", "Dosa", 14900, "veg", True),
    ("Egg Hakka Noodles", "Wok Street", "Chinese", "Noodles", 17900, "egg", True),
    ("Gulab Jamun (2 pcs)", "Sweet Corner", "North Indian", "Desserts", 7900, "veg", False),
]

def size(*options):
    return {"name": "Size", "required": True, "choices": [{"name": n, "extra_paise": p} for n, p in options]}


def extra(name, paise):
    return {"name": name, "extra_paise": paise}


# Descriptions, sizes and add-ons for a few meals, so the meal details screen has real choices to show.
DETAILS = {
    "Margherita Pizza": {"description": "Tomato sauce, fresh mozzarella and basil on a thin crust.",
                         "option_groups": [size(("Regular 7 inch", 0), ("Medium 10 inch", 12000), ("Large 12 inch", 22000)),
                                           {"name": "Crust", "required": False, "choices": [extra("Thin", 0), extra("Cheese burst", 9900)]}],
                         "add_ons": [extra("Extra cheese", 4000), extra("Jalapeños", 3000), extra("Olives", 3000)]},
    "Chicken Biryani": {"description": "Slow-cooked dum biryani with tender chicken, served with raita.",
                        "option_groups": [size(("Half", 0), ("Full", 14000))],
                        "add_ons": [extra("Extra raita", 2000), extra("Boiled egg", 2500), extra("Salan", 3000)]},
    "Classic Cheeseburger": {"description": "Grilled chicken patty, cheddar, lettuce and house sauce.",
                             "option_groups": [{"name": "Spice level", "required": True, "choices": [extra("Mild", 0), extra("Medium", 0), extra("Hot", 0)]}],
                             "add_ons": [extra("Extra patty", 7000), extra("Fries", 6000), extra("Cold drink", 5000)]},
    "Masala Dosa": {"description": "Crisp dosa with spiced potato filling, sambar and coconut chutney.",
                    "option_groups": [], "add_ons": [extra("Extra chutney", 1500), extra("Butter", 2000)]},
}
# Approximate nutrition per regular serving (sample data). Admin can edit later; the customer app shows
# "Under 500 kcal" and "High protein" filters whenever meals have it.
NUTRITION = {
    "Margherita Pizza": (620, 24), "Paneer Tikka Pizza": (720, 30), "Chicken Biryani": (680, 32),
    "Veg Dum Biryani": (540, 12), "Classic Cheeseburger": (560, 28), "Aloo Tikki Burger": (430, 10),
    "Masala Dosa": (390, 8), "Egg Hakka Noodles": (480, 16), "Gulab Jamun (2 pcs)": (300, 4),
}


COMBO = ("Pizza and burger combo", "Basil & Brick", ["Margherita Pizza", "Aloo Tikki Burger"], 32900)


def now() -> datetime:
    return datetime.now(timezone.utc)


async def upsert(collection, key: dict, values: dict):
    stamp = now()
    await collection.update_one(key, {"$set": {**values, "updated_at": stamp}, "$setOnInsert": {"created_at": stamp}}, upsert=True)
    return await collection.find_one(key)


async def seed() -> dict:
    db = get_db()
    # Platform settings are managed by admins; reseeding must not reset them.
    stamp = now()
    await db.settings.update_one({"_id": "platform"}, {"$setOnInsert": {
        "created_at": stamp, "updated_at": stamp,
        "default_pickup_address": PICKUP,
        "fees": {"platform_paise": 500, "packaging_paise": 0, "delivery_per_km_paise": 800, "min_delivery_paise": 2000},
        "partner_rates": {"base_paise": 2500, "per_km_paise": 600},
        "partner_cash_limit_paise": 200000, "order_timeout_min": 5, "otp_radius_m": 200, "complaint_window_hrs": 2,
    }}, upsert=True)
    cuisines = {name: (await upsert(db.cuisines, {"name": name}, {"hidden": False}))["_id"] for name in CUISINES}
    categories = {name: (await upsert(db.categories, {"name": name}, {"hidden": False, "order": i}))["_id"]
                  for i, name in enumerate(CATEGORIES)}
    meals = {}
    for name, label, cuisine, category, price, food_type, in_stock in MEALS:
        doc = await upsert(db.menu_items, {"name": name, "restaurant_name": label}, {
            "item_type": "meal", "cuisine_id": cuisines[cuisine], "category_ids": [categories[category]],
            "price_paise": price, "food_type": food_type, "in_stock": in_stock, "deleted": False,
            "nutrition": {"calories": NUTRITION[name][0], "protein_g": NUTRITION[name][1]},
            **DETAILS.get(name, {})})
        meals[name] = doc
    name, label, parts, price = COMBO
    members = [meals[part] for part in parts]
    strongest = max((m["food_type"] for m in members), key=["veg", "egg", "non_veg"].index)
    await upsert(db.menu_items, {"name": name, "restaurant_name": label}, {
        "item_type": "combo", "item_ids": [m["_id"] for m in members], "category_ids": [],
        "price_paise": price, "food_type": strongest, "in_stock": True, "deleted": False})

    admin = None
    if settings.admin_email and settings.admin_password:
        email = settings.admin_email.strip().lower()
        existing = await db.users.find_one({"role": "admin"})
        if existing is None:
            stamp = now()
            await db.users.insert_one({"name": "Bitezy admin", "email": email, "password_hash": hash_password(settings.admin_password),
                                       "role": "admin", "status": "active", "token_version": 0, "failed_logins": 0,
                                       "created_at": stamp, "updated_at": stamp})
        admin = email
    return {"cuisines": len(cuisines), "categories": len(categories), "meals": len(MEALS) + 1, "admin": admin}


async def main() -> None:
    await connect()
    try:
        result = await seed()
    finally:
        await close()
    print(f"Seeded {result['meals']} meals, {result['categories']} categories and {result['cuisines']} cuisines."
          + (f" Admin: {result['admin']}" if result["admin"] else " No admin (set ADMIN_EMAIL and ADMIN_PASSWORD)."))


if __name__ == "__main__":
    asyncio.run(main())

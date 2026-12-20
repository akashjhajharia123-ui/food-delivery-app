"""Meal customization: the server checks every size and add-on and works out the price itself."""
import pytest

from app.db.mongo import get_db

pytestmark = pytest.mark.anyio

SIZE = {"name": "Size", "required": True, "choices": [{"name": "Regular", "extra_paise": 0}, {"name": "Large", "extra_paise": 12000}]}
CHEESE = {"name": "Extra cheese", "extra_paise": 4000}


async def pizza_id(client):
    meals = (await client.get("/customer/meals")).json()["data"]
    meal = next(m for m in meals if m.get("item_type") == "meal" and m["in_stock"])
    await get_db().menu_items.update_one({"name": meal["name"]}, {"$set": {"option_groups": [SIZE], "add_ons": [CHEESE]}})
    return meal["_id"], meal["price_paise"]


async def add(client, meal_id, choices=None, add_ons=None):
    return await client.post("/customer/cart/items", json={"menu_item_id": meal_id, "qty": 1,
                                                           "choices": choices or {}, "add_ons": add_ons or []})


async def test_valid_customization_is_priced_by_the_server(client):
    meal_id, base = await pizza_id(client)
    response = await add(client, meal_id, {"Size": "Large"}, ["Extra cheese"])
    assert response.status_code == 200
    assert response.json()["data"]["unit_price_paise"] == base + 12000 + 4000


async def test_invalid_customization_is_rejected_and_not_saved(client):
    meal_id, _ = await pizza_id(client)
    assert (await add(client, meal_id)).status_code == 422                                   # required size missing
    assert (await add(client, meal_id, {"Size": "Free Large"})).status_code == 422           # choice that does not exist
    assert (await add(client, meal_id, {"Size": "Large", "Crust": "Thin"})).status_code == 422  # group that does not exist
    assert (await add(client, meal_id, {"Size": "Large"}, ["Gold flakes"])).status_code == 422  # add-on that does not exist
    assert (await add(client, meal_id, {"Size": "Large"}, ["Extra cheese"] * 2)).status_code == 422  # same add-on twice
    assert await get_db().carts.count_documents({}) == 0


async def test_sample_pizza_has_sizes_and_add_ons(client):
    meals = (await client.get("/customer/meals")).json()["data"]
    pizza = next(m for m in meals if m["name"] == "Margherita Pizza")
    details = (await client.get(f"/customer/meals/{pizza['_id']}")).json()["data"]
    assert details["description"] and details["option_groups"][0]["name"] == "Size"
    response = await add(client, pizza["_id"], {"Size": "Medium 10 inch", "Crust": "Cheese burst"}, ["Olives"])
    assert response.json()["data"]["unit_price_paise"] == 24900 + 12000 + 9900 + 3000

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


async def test_same_choices_merge_and_different_choices_stay_separate(client):
    meal_id, _ = await pizza_id(client)
    await add(client, meal_id, {"Size": "Large"}, ["Extra cheese"])
    items = (await add(client, meal_id, {"Size": "Large"}, ["Extra cheese"])).json()["data"]["items"]
    assert len(items) == 1 and items[0]["qty"] == 2
    items = (await add(client, meal_id, {"Size": "Regular"})).json()["data"]["items"]
    assert [i["qty"] for i in items] == [2, 1]


async def test_one_line_cannot_go_past_fifty(client):
    meal_id, _ = await pizza_id(client)
    body = {"menu_item_id": meal_id, "qty": 50, "choices": {"Size": "Large"}, "add_ons": []}
    assert (await client.post("/customer/cart/items", json=body)).status_code == 200
    assert (await client.post("/customer/cart/items", json={**body, "qty": 1})).status_code == 422


async def test_cart_line_quantity_can_be_changed_and_removed(client):
    meal_id, _ = await pizza_id(client)
    await add(client, meal_id, {"Size": "Large"})
    await add(client, meal_id, {"Size": "Regular"})
    edit = lambda i, qty, mid=meal_id: client.patch(f"/customer/cart/items/{i}", json={"menu_item_id": mid, "qty": qty})
    assert (await edit(0, 3)).json()["data"]["items"][0]["qty"] == 3
    assert (await edit(1, 1, "0" * 24)).status_code == 404          # wrong meal for that line
    items = (await edit(0, 0)).json()["data"]["items"]
    assert [i["choices"]["Size"] for i in items] == ["Regular"]
    assert (await edit(0, 0)).json()["data"]["items"] == []


async def test_combo_is_unavailable_when_a_meal_inside_is_sold_out(client):
    meals = (await client.get("/customer/meals")).json()["data"]
    combo = next(m for m in meals if m.get("item_type") == "combo")
    await get_db().menu_items.update_one({"name": "Aloo Tikki Burger"}, {"$set": {"in_stock": False}})
    assert (await client.get(f"/customer/meals/{combo['_id']}")).json()["data"]["in_stock"] is False
    assert (await add(client, combo["_id"])).status_code == 404

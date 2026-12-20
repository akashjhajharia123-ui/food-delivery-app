"""A guest's cart moves into the customer's cart once, right after they sign in."""
import pytest

from app.db.mongo import get_db
from tests.conftest import sign_up_customer
from tests.test_meal_customization import add, pizza_id

pytestmark = pytest.mark.anyio


async def cart(client):
    return (await client.get("/customer/cart/current")).json()["data"]["items"]


async def test_guest_cart_moves_into_account_once(client):
    meal_id, _ = await pizza_id(client)
    await add(client, meal_id, {"Size": "Large"})
    await add(client, meal_id, {"Size": "Regular"}, ["Extra cheese"])
    assert await get_db().carts.count_documents({"guest_id": {"$exists": True}}) == 1
    await sign_up_customer(client)
    items = await cart(client)
    assert sorted(i["choices"]["Size"] for i in items) == ["Large", "Regular"]
    assert await get_db().carts.count_documents({"guest_id": {"$exists": True}}) == 0
    assert "guest_id" not in client.cookies
    assert len(await cart(client)) == 2              # reading again does not merge twice


async def test_identical_lines_combine_and_different_lines_stay(client):
    meal_id, _ = await pizza_id(client)
    await sign_up_customer(client)
    await add(client, meal_id, {"Size": "Large"})    # saved in the customer's cart
    await client.post("/auth/logout")
    body = {"menu_item_id": meal_id, "qty": 2, "choices": {"Size": "Large"}, "add_ons": []}
    await client.post("/customer/cart/items", json=body)            # now a guest again
    await add(client, meal_id, {"Size": "Regular"})
    login = await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})
    assert login.status_code == 200
    items = await cart(client)
    assert {i["choices"]["Size"]: i["qty"] for i in items} == {"Large": 3, "Regular": 1}


async def test_adding_after_sign_in_also_merges(client):
    meal_id, _ = await pizza_id(client)
    await add(client, meal_id, {"Size": "Large"})
    await sign_up_customer(client)
    items = (await add(client, meal_id, {"Size": "Large"})).json()["data"]["items"]
    assert len(items) == 1 and items[0]["qty"] == 2

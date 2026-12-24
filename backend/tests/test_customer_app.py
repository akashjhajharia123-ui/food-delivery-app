"""Customer side: addresses, checkout, orders, cancel and refunds, wallet, help, account."""
from datetime import timedelta
from uuid import uuid4

import pytest

from app.db.mongo import get_db
from app.routers import utcnow
from tests.conftest import sign_up_customer
from tests.test_meal_customization import add

pytestmark = pytest.mark.anyio
HIRANANDANI = {"label": "Home", "line": "Flat 12, Lake Homes, Powai", "landmark": "Near the lake",
               "latitude": 19.1197, "longitude": 72.9052}


async def ready_customer(client, wallet=0):
    """A signed-in customer with one saved address and two meals in the cart."""
    await sign_up_customer(client)
    # Ordering needs a verified mobile; the linking flow itself is tested in test_account_linking.py.
    await get_db().users.update_one({"email": "riya@example.com"}, {"$set": {"phone": "+919800000001", "phone_verified_at": utcnow()}})
    if wallet:
        await get_db().users.update_one({"email": "riya@example.com"}, {"$set": {"wallet_balance_paise": wallet}})
    address = (await client.post("/customer/addresses", json=HIRANANDANI)).json()["data"][0]
    meals = {m["name"]: m for m in (await client.get("/customer/meals")).json()["data"]}
    await add(client, meals["Margherita Pizza"]["_id"], {"Size": "Medium 10 inch"}, ["Olives"])   # 249+120+30 = 399
    await add(client, meals["Masala Dosa"]["_id"])                                                  # 149
    return address["_id"], meals


async def preview(client, address_id, method="cod", tip=0):
    return await client.post("/customer/checkout/preview", json={"address_id": address_id, "payment_method": method, "tip_paise": tip})


async def place(client, address_id, total, method="cod", tip=0, key=None):
    return await client.post("/customer/orders", headers={"Idempotency-Key": key or str(uuid4())},
                             json={"address_id": address_id, "payment_method": method, "tip_paise": tip,
                                   "expected_total_paise": total, "no_cutlery": True, "instructions": "Ring once"})


async def test_addresses_default_area_check_and_delete(client):
    await sign_up_customer(client)
    far = {**HIRANANDANI, "latitude": 18.52, "longitude": 73.85}   # Pune
    assert (await client.post("/customer/addresses", json=far)).status_code == 422
    first = (await client.post("/customer/addresses", json=HIRANANDANI)).json()["data"]
    work = {**HIRANANDANI, "label": "Work", "line": "IIT Bombay main gate, Powai", "latitude": 19.1334, "longitude": 72.9133}
    both = (await client.post("/customer/addresses", json=work)).json()["data"]
    assert [a["label"] for a in both] == ["Home", "Work"] and both[0]["is_default"]
    swapped = (await client.post(f"/customer/addresses/{both[1]['_id']}/default")).json()["data"]
    assert [a["label"] for a in swapped] == ["Work", "Home"]
    left = (await client.delete(f"/customer/addresses/{first[0]['_id']}")).json()["data"]
    assert [a["label"] for a in left] == ["Work"]


async def test_preview_is_priced_by_the_server(client):
    address_id, _ = await ready_customer(client)
    data = (await preview(client, address_id, tip=2000)).json()["data"]
    bill = data["bill"]
    assert bill["items_paise"] == 39900 + 14900
    assert bill["gst_paise"] == round(54800 * 0.05)
    assert bill["delivery_fee_paise"] == 2000                    # under 2.5 km, so the minimum fee
    assert bill["total_paise"] == 54800 + 2740 + 2000 + 500
    assert data["payable_paise"] == bill["total_paise"] + 2000   # tip is on top of the bill


async def test_cash_order_saves_a_snapshot_and_empties_the_cart(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    response = await place(client, address_id, total, tip=1000)
    assert response.status_code == 201
    order = response.json()["data"]["order"]
    assert order["status"] == "placed" and order["no_cutlery"] and order["instructions"] == "Ring once"
    assert order["payment"] == {"method": "cod", "wallet_used_paise": 0, "to_collect_paise": total + 1000, "status": "pending"}
    assert order["items"][0]["name"] == "Margherita Pizza" and order["items"][0]["price_paise"] == 39900
    assert (await client.get("/customer/cart/current")).json()["data"]["items"] == []
    notes = (await client.get("/customer/notifications")).json()["data"]
    assert notes["unread"] == 1 and notes["items"][0]["title"] == "Order placed"
    # A later price change does not touch the saved order.
    await get_db().menu_items.update_one({"name": "Margherita Pizza"}, {"$set": {"price_paise": 99900}})
    again = (await client.get(f"/customer/orders/{order['_id']}")).json()["data"]
    assert again["items"][0]["price_paise"] == 39900


async def test_retrying_with_the_same_key_never_makes_two_orders(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    key = str(uuid4())
    first = (await place(client, address_id, total, key=key)).json()["data"]
    second = (await place(client, address_id, total, key=key)).json()["data"]
    assert second["replayed"] and second["order"]["_id"] == first["order"]["_id"]
    assert await get_db().orders.count_documents({}) == 1
    assert (await client.post("/customer/orders", json={"address_id": address_id, "payment_method": "cod",
                                                        "expected_total_paise": total})).status_code == 422  # key required


async def test_changed_price_is_shown_before_ordering(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    await get_db().menu_items.update_one({"name": "Masala Dosa"}, {"$set": {"price_paise": 15900}})
    assert (await place(client, address_id, total)).status_code == 409
    assert await get_db().orders.count_documents({}) == 0


async def test_sold_out_meal_blocks_checkout(client):
    address_id, _ = await ready_customer(client)
    await get_db().menu_items.update_one({"name": "Masala Dosa"}, {"$set": {"in_stock": False}})
    response = await preview(client, address_id)
    assert response.status_code == 409 and "Masala Dosa" in response.json()["message"]


async def test_wallet_payment_and_cancel_refund(client):
    address_id, _ = await ready_customer(client, wallet=100000)
    data = (await preview(client, address_id, "wallet", tip=500)).json()["data"]
    assert data["wallet_enough"]
    order = (await place(client, address_id, data["bill"]["total_paise"], "wallet", tip=500)).json()["data"]["order"]
    paid = data["payable_paise"]
    assert order["payment"] == {"method": "wallet", "wallet_used_paise": paid, "to_collect_paise": 0, "status": "paid"}
    wallet = (await client.get("/customer/wallet")).json()["data"]
    assert wallet["balance_paise"] == 100000 - paid and wallet["transactions"][0]["reason"] == "order_payment"
    cancel = (await client.post(f"/customer/orders/{order['_id']}/cancel", json={"reason": "Ordered by mistake"})).json()["data"]
    assert cancel == {"status": "cancelled", "refund_paise": paid, "replayed": False}
    assert (await client.get("/customer/wallet")).json()["data"]["balance_paise"] == 100000
    again = (await client.post(f"/customer/orders/{order['_id']}/cancel", json={})).json()["data"]
    assert again["replayed"] and (await client.get("/customer/wallet")).json()["data"]["balance_paise"] == 100000


async def test_low_wallet_balance_is_refused(client):
    address_id, _ = await ready_customer(client, wallet=1000)
    data = (await preview(client, address_id, "wallet")).json()["data"]
    assert not data["wallet_enough"]
    assert (await place(client, address_id, data["bill"]["total_paise"], "wallet")).status_code == 409
    assert (await client.get("/customer/cart/current")).json()["data"]["items"]   # cart untouched


async def test_cannot_cancel_after_the_kitchen_accepts(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    order = (await place(client, address_id, total)).json()["data"]["order"]
    await get_db().orders.update_one({"order_no": order["order_no"]}, {"$set": {"status": "accepted"}})
    assert (await client.post(f"/customer/orders/{order['_id']}/cancel", json={})).status_code == 409
    lists = (await client.get("/customer/orders")).json()["data"]
    assert [o["order_no"] for o in lists["active"]] == [order["order_no"]] and lists["past"] == []


async def test_other_customers_cannot_see_my_order(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    order = (await place(client, address_id, total)).json()["data"]["order"]
    await client.post("/auth/logout")
    await sign_up_customer(client, email="sam@example.com", password="sam-password-123")
    assert (await client.get(f"/customer/orders/{order['_id']}")).status_code == 404
    assert (await client.post(f"/customer/orders/{order['_id']}/cancel", json={})).status_code == 404


async def test_help_requests_only_within_two_hours_of_delivery(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    order = (await place(client, address_id, total)).json()["data"]["order"]
    body = {"order_id": order["_id"], "type": "missing_item", "description": "The olives were missing."}
    assert (await client.post("/customer/complaints", json=body)).status_code == 409          # not delivered yet
    delivered = {"status": "delivered", "at": utcnow(), "event": "Delivered"}
    await get_db().orders.update_one({"order_no": order["order_no"]}, {"$set": {"status": "delivered"}, "$push": {"status_history": delivered}})
    ticket = await client.post("/customer/complaints", json=body)
    assert ticket.status_code == 201 and ticket.json()["data"]["status"] == "open"
    assert (await client.post("/customer/complaints", json=body)).status_code == 409          # one open report per order
    await get_db().complaints.delete_many({})
    old = {"status_history.$[d].at": utcnow() - timedelta(hours=3)}
    await get_db().orders.update_one({"order_no": order["order_no"]}, {"$set": old}, array_filters=[{"d.status": "delivered"}])
    assert (await client.post("/customer/complaints", json=body)).status_code == 409          # too late


async def test_export_and_deletion_request(client):
    address_id, _ = await ready_customer(client)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    order = (await place(client, address_id, total)).json()["data"]["order"]
    export = (await client.get("/customer/account/export")).json()["data"]
    assert export["orders"][0]["order_no"] == order["order_no"] and export["profile"]["addresses"]
    assert "password_hash" not in str(export) and "client_key" not in str(export)
    assert (await client.post("/customer/account/deletion")).status_code == 409               # order still active
    await client.post(f"/customer/orders/{order['_id']}/cancel", json={})
    request = await client.post("/customer/account/deletion")
    assert request.status_code == 201 and request.json()["data"]["status"] == "pending"
    assert (await client.post("/customer/account/deletion")).status_code == 409
    assert (await client.get("/customer/account/deletion")).json()["data"]["status"] == "pending"


async def test_guests_cannot_use_account_routes(client):
    for path in ["/customer/addresses", "/customer/orders", "/customer/wallet", "/customer/account/export"]:
        assert (await client.get(path)).status_code == 401

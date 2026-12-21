"""Customer extras: discovery, favourites, reorder, filters, reviews, checkout options, help photos, disputes, invoices."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from gridfs import AsyncGridFSBucket

from app.db.mongo import get_db
from app.routers import utcnow
from tests.conftest import sign_up_customer
from tests.test_customer_app import place, preview, ready_customer
from tests.test_meal_customization import add

pytestmark = pytest.mark.anyio
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


async def names(client, q):
    return [m["name"] for m in (await client.get("/customer/search", params={"q": q})).json()["data"]["items"]]


async def ordered(client, wallet=0, **extra):
    address_id, meals = await ready_customer(client, wallet)
    total = (await preview(client, address_id)).json()["data"]["bill"]["total_paise"]
    order = (await place(client, address_id, total)).json()["data"]["order"]
    return order, address_id, meals


async def deliver(order_no, ago=timedelta(minutes=5)):
    entry = {"status": "delivered", "at": utcnow() - ago, "event": "Delivered"}
    await get_db().orders.update_one({"order_no": order_no}, {"$set": {"status": "delivered"}, "$push": {"status_history": entry}})


async def test_hindi_names_and_spelling_mistakes_still_find_meals(client):
    assert "Aloo Tikki Burger" in await names(client, "potato burger")
    assert "Chicken Biryani" in await names(client, "murgh biryani")
    assert "Egg Hakka Noodles" in await names(client, "anda chowmein")
    assert "Margherita Pizza" in await names(client, "margerita")        # spelling tolerance
    assert "Paneer Tikka Pizza" in await names(client, "panner")
    assert await names(client, "sushi") == []


async def test_cuisines_and_bestseller_labels(client):
    home = (await client.get("/customer/home")).json()["data"]
    italian = next(c["_id"] for c in home["cuisines"] if c["name"] == "Italian")
    meals = (await client.get("/customer/meals", params={"cuisine": italian})).json()["data"]
    assert {m["name"] for m in meals} == {"Margherita Pizza", "Paneer Tikka Pizza"}
    assert not any(m["bestseller"] for m in home["items"])
    order, _, _ = await ordered(client)
    await deliver(order["order_no"])
    best = {m["name"] for m in (await client.get("/customer/home")).json()["data"]["items"] if m["bestseller"]}
    assert best == {"Margherita Pizza", "Masala Dosa"}


async def test_veg_mode_recent_searches_and_favourites(client):
    await sign_up_customer(client)
    assert (await client.patch("/customer/preferences", json={"veg_mode": True})).json()["data"] == {"veg_mode": True}
    assert (await client.get("/customer/preferences")).json()["data"]["veg_mode"] is True
    for q in ["pizza", "biryani", "Pizza", "dosa", "burger", "noodles", "jamun"]:
        await client.post("/customer/searches", json={"q": q})
    assert (await client.get("/customer/searches")).json()["data"] == ["jamun", "noodles", "burger", "dosa", "Pizza"]
    assert (await client.delete("/customer/searches")).json()["data"] == []
    meals = {m["name"]: m["_id"] for m in (await client.get("/customer/meals")).json()["data"]}
    await client.put(f"/customer/favourites/{meals['Masala Dosa']}")
    await client.put(f"/customer/favourites/{meals['Masala Dosa']}")              # no duplicates
    await client.put(f"/customer/favourites/{meals['Chicken Biryani']}")
    assert [m["name"] for m in (await client.get("/customer/favourites")).json()["data"]] == ["Masala Dosa", "Chicken Biryani"]
    await client.delete(f"/customer/favourites/{meals['Masala Dosa']}")
    assert [m["name"] for m in (await client.get("/customer/favourites")).json()["data"]] == ["Chicken Biryani"]
    assert (await client.put("/customer/favourites/" + "0" * 24)).status_code == 404


async def test_reorder_skips_sold_out_meals(client):
    order, _, _ = await ordered(client)
    await get_db().menu_items.update_one({"name": "Masala Dosa"}, {"$set": {"in_stock": False}})
    result = (await client.post(f"/customer/orders/{order['_id']}/reorder")).json()["data"]
    assert result["added"] == ["Margherita Pizza"] and result["skipped"] == ["Masala Dosa"]
    assert result["items"][0]["choices"] == {"Size": "Medium 10 inch"} and result["items"][0]["add_ons"] == ["Olives"]


async def test_order_history_filters(client):
    order, _, _ = await ordered(client)
    lists = (await client.get("/customer/orders", params={"restaurant": "Basil & Brick"})).json()["data"]
    assert [o["order_no"] for o in lists["active"]] == [order["order_no"]]
    assert lists["restaurants"] == ["Basil & Brick", "South Express"]
    assert (await client.get("/customer/orders", params={"restaurant": "Wok Street"})).json()["data"]["active"] == []
    old = (datetime.now(timezone.utc) - timedelta(days=5)).date().isoformat()
    assert (await client.get("/customer/orders", params={"to": old})).json()["data"]["active"] == []
    today = datetime.now(timezone.utc).date().isoformat()
    assert len((await client.get("/customer/orders", params={"from": today, "to": today})).json()["data"]["active"]) == 1


async def test_food_review_after_delivery(client):
    order, _, _ = await ordered(client)
    assert (await client.post("/customer/reviews", json={"order_id": order["_id"], "kind": "food", "stars": 5})).status_code == 409
    await deliver(order["order_no"])
    detail = (await client.get(f"/customer/orders/{order['_id']}")).json()["data"]
    assert detail["can_review_food"] and not detail["can_review_partner"]    # no partner on this test order
    review = await client.post("/customer/reviews", json={"order_id": order["_id"], "kind": "food", "stars": 4, "text": "Tasty"})
    assert review.status_code == 201
    detail = (await client.get(f"/customer/orders/{order['_id']}")).json()["data"]
    assert detail["food_review"]["stars"] == 4 and not detail["can_review_food"]


async def test_checkout_options_rules(client):
    address_id, _ = await ready_customer(client, wallet=200000)
    base = {"address_id": address_id, "payment_method": "cod"}
    ask = lambda **extra: client.post("/customer/checkout/preview", json={**base, **extra})
    assert (await ask(leave_at_door=True)).status_code == 422                       # cash can't be left at the door
    assert (await ask(gift_message="Happy birthday!")).status_code == 422           # a gift needs a recipient
    assert (await ask(recipient={"name": "Maa", "phone": "12345"})).status_code == 422
    soon = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    assert (await ask(scheduled_for=soon)).status_code == 422
    night = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=20, minute=0).isoformat()   # 1:30 am IST
    assert (await ask(scheduled_for=night)).status_code == 422


async def test_scheduled_gift_order_for_someone_else(client):
    address_id, _ = await ready_customer(client, wallet=200000)
    when = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)  # 1:30 pm IST
    body = {"address_id": address_id, "payment_method": "wallet", "allergy_note": "No peanuts",
            "scheduled_for": when.isoformat(), "recipient": {"name": "Maa", "phone": "98765 43210"}, "save_recipient": True,
            "gift_message": "Happy birthday!", "hide_prices": True, "leave_at_door": True}
    total = (await client.post("/customer/checkout/preview", json=body)).json()["data"]["bill"]["total_paise"]
    response = await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())}, json={**body, "expected_total_paise": total})
    assert response.status_code == 201, response.text
    order = response.json()["data"]["order"]
    assert order["recipient"] == {"name": "Maa", "phone": "+919876543210"} and order["hide_prices"] and order["leave_at_door"]
    assert order["allergy_note"] == "No peanuts" and order["scheduled_for"].startswith(when.strftime("%Y-%m-%dT08:00"))
    assert (await client.get("/customer/recipients")).json()["data"] == [{"name": "Maa", "phone": "+919876543210"}]
    assert await get_db().fake_outbox.count_documents({"to": "+919876543210", "channel": "sms"}) == 1
    assert (await client.delete("/customer/recipients/9876543210")).json()["data"] == []


async def test_payment_dispute_window_and_photos(client):
    order, _, _ = await ordered(client)
    await client.post(f"/customer/orders/{order['_id']}/cancel", json={})
    body = {"order_id": order["_id"], "type": "payment", "description": "I was charged but the order was cancelled."}
    ticket = await client.post("/customer/complaints", json=body)
    assert ticket.status_code == 201
    complaint_id = ticket.json()["data"]["_id"]
    photo = lambda data, name="p.png": client.post(f"/customer/complaints/{complaint_id}/photos", files={"file": (name, data, "image/png")})
    assert (await photo(b"not an image", "x.txt")).status_code == 415
    for count in (1, 2, 3):
        assert (await photo(PNG)).json()["data"]["photos"] == count
    assert (await photo(PNG)).status_code == 409
    stored = await get_db().files.find_one({"metadata.kind": "complaint_photo"})
    assert stored["metadata"]["private"] is True
    await get_db().complaints.delete_many({})
    await get_db().orders.update_one({"order_no": order["order_no"]}, {"$set": {"status_history.$[c].at": utcnow() - timedelta(days=31)}},
                                     array_filters=[{"c.status": "cancelled"}])
    assert (await client.post("/customer/complaints", json=body)).status_code == 409


async def test_tax_invoice_after_delivery(client):
    order, _, _ = await ordered(client)
    assert (await client.get(f"/customer/orders/{order['_id']}/invoice")).status_code == 409
    await deliver(order["order_no"])
    invoice = (await client.get(f"/customer/orders/{order['_id']}/invoice")).json()["data"]
    assert invoice["invoice_no"] == "INV-" + order["order_no"]
    assert invoice["cgst_paise"] + invoice["sgst_paise"] == invoice["bill"]["gst_paise"]
    assert invoice["items"][0]["extras"] == ["Medium 10 inch", "Olives"]


async def test_public_meal_photo(client):
    db = get_db()
    meal = await db.menu_items.find_one({"name": "Masala Dosa"})
    assert (await client.get(f"/customer/meals/{meal['_id']}/photo")).status_code == 404
    grid = await AsyncGridFSBucket(db).upload_from_stream("dosa.png", PNG)
    file = await db.files.insert_one({"filename": "dosa.png", "contentType": "image/png", "length": len(PNG), "gridfs_id": grid,
                                      "metadata": {"kind": "meal_photo", "owner_id": meal["_id"], "private": False},
                                      "created_at": utcnow(), "updated_at": utcnow()})
    await db.menu_items.update_one({"_id": meal["_id"]}, {"$set": {"photo_file_id": file.inserted_id}})
    response = await client.get(f"/customer/meals/{meal['_id']}/photo")
    assert response.status_code == 200 and response.headers["content-type"] == "image/png" and response.content == PNG

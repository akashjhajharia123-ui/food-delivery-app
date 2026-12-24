"""Last customer pieces: time estimates, changing a verified contact, help during an order,
the recipient's tracking link, and nutrition data."""
import re
from uuid import uuid4

import pytest

from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from tests.conftest import sign_up_customer
from tests.test_customer_app import place, preview, ready_customer

pytestmark = pytest.mark.anyio


async def test_delivery_time_estimates(client):
    address_id, _ = await ready_customer(client)
    estimate = (await client.get("/customer/delivery-estimate")).json()["data"]
    assert estimate["label"] == "Home" and estimate["eta_min"] == [30, 40] and estimate["delivery_fee_paise"] == 2000
    data = (await preview(client, address_id)).json()["data"]
    assert data["eta_min"] == [30, 40]
    order = (await place(client, address_id, data["bill"]["total_paise"])).json()["data"]["order"]
    detail = (await client.get(f"/customer/orders/{order['_id']}")).json()["data"]
    assert len(detail["arrive_between"]) == 2


async def test_changing_a_verified_mobile_needs_the_password(client):
    await ready_customer(client)                   # has +919800000001 verified and a password
    assert (await client.post("/customer/account/phone", json={"phone": "9811100000"})).status_code == 403
    wrong = await client.post("/customer/account/phone", json={"phone": "9811100000", "current_password": "nope-nope-nope"})
    assert wrong.status_code == 403
    sent = await client.post("/customer/account/phone", json={"phone": "9811100000", "current_password": "riya-password-123"})
    assert sent.status_code == 200
    msg = await get_db().fake_outbox.find_one({"to": "+919811100000", "subject": "Verify mobile"})
    code = reveal_text(msg["body"]).split(" is ")[1][:6]
    done = await client.post("/customer/account/phone/verify", json={"code": code})
    assert done.json()["data"]["user"]["phone"] == "+919811100000"


async def test_changing_email_needs_the_password_and_the_new_address_signs_in(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "demo_sms_enabled", True)
    await sign_up_customer(client)
    assert (await client.post("/customer/account/email", json={"email": "riya@example.com"})).status_code == 409
    assert (await client.post("/customer/account/email", json={"email": "riya.new@example.com"})).status_code == 403
    assert (await client.post("/customer/account/email", json={"email": "riya.new@example.com",
                                                              "current_password": "riya-password-123"})).status_code == 200
    inbox = (await client.get("/customer/account/demo-inbox", headers={"Host": "127.0.0.1:8001", "Origin": "http://127.0.0.1:3000"})).json()["data"]
    token = next(m["token"] for m in inbox if m["channel"] == "email")
    assert (await client.post("/customer/account/email/verify", json={"token": token})).json()["data"]["user"]["email"] == "riya.new@example.com"
    await client.post("/auth/logout")
    assert (await client.post("/auth/login", json={"email": "riya.new@example.com", "password": "riya-password-123"})).status_code == 200
    assert (await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})).status_code == 401


async def test_help_while_the_order_is_on_its_way(client):
    address_id, _ = await ready_customer(client)
    order = (await place(client, address_id, (await preview(client, address_id)).json()["data"]["bill"]["total_paise"])).json()["data"]["order"]
    late = {"order_id": order["_id"], "type": "late", "description": "It has been a long time already."}
    assert (await client.post("/customer/complaints", json={**late, "type": "quality"})).status_code == 409
    assert (await client.post("/customer/complaints", json=late)).status_code == 201


async def test_gift_recipient_gets_a_private_tracking_link(client):
    address_id, _ = await ready_customer(client, wallet=200000)
    body = {"address_id": address_id, "payment_method": "wallet", "recipient": {"name": "Maa", "phone": "9876543210"},
            "gift_message": "Happy birthday!", "hide_prices": True}
    total = (await client.post("/customer/checkout/preview", json=body)).json()["data"]["bill"]["total_paise"]
    placed = (await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())},
                                json={**body, "expected_total_paise": total})).json()["data"]
    assert "tracking_token_hash" not in placed["order"] and "track_token" not in placed
    text = reveal_text((await get_db().fake_outbox.find_one({"to": "+919876543210", "subject": "Food is on its way to you"}))["body"])
    token = re.search(r"/track/([\w-]+)", text).group(1)
    await client.post("/auth/logout")                                 # the recipient isn't signed in
    view = (await client.get(f"/track/{token}")).json()["data"]
    assert view["recipient_name"] == "Maa" and view["gift_message"] == "Happy birthday!" and view["status"] == "placed"
    assert view["prices_hidden"] and "total_paise" not in view and all("price_paise" not in i for i in view["items"])
    assert (await client.get("/track/" + "x" * 32)).status_code == 404


async def test_meals_carry_nutrition(client):
    meals = {m["name"]: m for m in (await client.get("/customer/meals")).json()["data"]}
    assert meals["Masala Dosa"]["nutrition"] == {"calories": 390, "protein_g": 8}

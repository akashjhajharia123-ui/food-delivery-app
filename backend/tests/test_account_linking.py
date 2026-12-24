"""One account, both sign-in methods: add a verified mobile to an email account and an email to a mobile account."""
from uuid import uuid4

import pytest

from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from app.routers import utcnow
from tests.conftest import sign_up_customer

pytestmark = pytest.mark.anyio
DEMO = {"Host": "127.0.0.1:8001", "Origin": "http://127.0.0.1:3000"}


async def sms_code(phone):
    msg = await get_db().fake_outbox.find_one({"to": phone, "subject": "Verify mobile"}, sort=[("created_at", -1)])
    return reveal_text(msg["body"]).split(" is ")[1][:6]


async def test_email_customer_adds_and_verifies_a_mobile(client, monkeypatch):
    await sign_up_customer(client)
    assert (await client.get("/customer/account/contact-status")).json()["data"]["phone_verified"] is False
    sent = await client.post("/customer/account/phone", json={"phone": "98111 22333"})
    assert sent.status_code == 200 and sent.json()["data"]["phone"] == "+919811122333"
    assert (await client.post("/customer/account/phone", json={"phone": "9811122333"})).status_code == 429   # 30 s cooldown
    assert (await client.post("/customer/account/phone/verify", json={"code": "000000"})).status_code == 400
    code = await sms_code("+919811122333")
    done = await client.post("/customer/account/phone/verify", json={"code": code})
    assert done.status_code == 200 and done.json()["data"]["user"]["phone"] == "+919811122333"
    status = (await client.get("/customer/account/contact-status")).json()["data"]
    assert status["phone_verified"] and status["pending_phone"] is None
    assert (await client.post("/customer/account/phone/verify", json={"code": code})).status_code == 410   # used once


async def test_five_wrong_codes_block_for_fifteen_minutes(client):
    await sign_up_customer(client)
    await client.post("/customer/account/phone", json={"phone": "9811122333"})
    for _ in range(4):
        assert (await client.post("/customer/account/phone/verify", json={"code": "111111"})).status_code == 400
    assert (await client.post("/customer/account/phone/verify", json={"code": "111111"})).status_code == 429
    right = await sms_code("+919811122333")
    assert (await client.post("/customer/account/phone/verify", json={"code": right})).status_code in (410, 429)


async def test_a_number_on_another_account_is_never_merged(client):
    await get_db().users.insert_one({"phone": "+919811122333", "phone_verified_at": utcnow(), "role": "customer",
                                     "status": "active", "token_version": 0, "created_at": utcnow(), "updated_at": utcnow()})
    await sign_up_customer(client)
    assert (await client.post("/customer/account/phone", json={"phone": "9811122333"})).status_code == 200   # no hint yet
    code = await sms_code("+919811122333")
    clash = await client.post("/customer/account/phone/verify", json={"code": code})
    assert clash.status_code == 409 and "another" in clash.json()["message"]
    assert (await get_db().users.find_one({"email": "riya@example.com"})).get("phone") is None


async def test_mobile_customer_adds_an_email_and_can_then_sign_in_with_it(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "demo_sms_enabled", True)
    # A mobile-only customer (as created by OTP sign-in) with a name.
    await sign_up_customer(client)
    await get_db().users.update_one({"email": "riya@example.com"}, {"$set": {"phone": "+919811122333", "phone_verified_at": utcnow()},
                                                                   "$unset": {"email": "", "password_hash": ""}})
    assert (await client.post("/customer/account/email", json={"email": "new@example.com"})).status_code == 422   # password needed
    sent = await client.post("/customer/account/email", json={"email": "New@Example.com", "password": "a-strong-passphrase"})
    assert sent.status_code == 200 and sent.json()["data"]["email"] == "new@example.com"
    inbox = (await client.get("/customer/account/demo-inbox", headers=DEMO)).json()["data"]
    token = next(m["token"] for m in inbox if m["channel"] == "email")
    assert (await client.post("/customer/account/email/verify", json={"token": "x" * 40})).status_code == 400
    done = await client.post("/customer/account/email/verify", json={"token": token})
    assert done.status_code == 200 and done.json()["data"]["user"]["email"] == "new@example.com"
    await client.post("/auth/logout")
    login = await client.post("/auth/login", json={"email": "new@example.com", "password": "a-strong-passphrase"})
    assert login.status_code == 200


async def test_ordering_needs_a_verified_mobile(client):
    await sign_up_customer(client)
    address = (await client.post("/customer/addresses", json={"label": "Home", "line": "Flat 1, Lake Homes, Powai",
                                                               "latitude": 19.1197, "longitude": 72.9052})).json()["data"][0]
    meal = next(m for m in (await client.get("/customer/meals")).json()["data"] if m["name"] == "Masala Dosa")
    await client.post("/customer/cart/items", json={"menu_item_id": meal["_id"], "qty": 1})
    body = {"address_id": address["_id"], "payment_method": "cod"}
    preview = (await client.post("/customer/checkout/preview", json=body)).json()["data"]
    assert preview["mobile_verified"] is False
    placed = await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())},
                               json={**body, "expected_total_paise": preview["bill"]["total_paise"]})
    assert placed.status_code == 409 and "mobile" in placed.json()["message"]


async def test_demo_inbox_only_for_local_demo(client):
    await sign_up_customer(client)
    assert (await client.get("/customer/account/demo-inbox")).status_code == 404     # no demo origin

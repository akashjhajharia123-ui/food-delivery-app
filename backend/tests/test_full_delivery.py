"""The whole order journey with the real admin and partner endpoints, no simulated steps."""
from uuid import uuid4

import pytest

from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from app.routers import utcnow
from tests.conftest import ADMIN
from tests.test_customer_app import HIRANANDANI, preview, ready_customer

pytestmark = pytest.mark.anyio
RIDER = {"email": "ravi.rider@example.com", "password": "ravi-password-123"}


async def make_partner(client):
    # An approved partner. (Partner sign-up itself is Kanishk's PR #3; on this branch it is created directly.)
    from app.core.security import hash_password
    from app.routers import new_doc
    await get_db().users.insert_one(new_doc(
        name="Ravi Rider", email=RIDER["email"], phone="+919811112222", password_hash=hash_password(RIDER["password"]),
        role="partner", status="active", token_version=0, failed_logins=0,
        partner={"online": False, "vehicle": {"type": "bike", "number": "MH01AB1234"}, "documents_file_ids": [], "cash_in_hand_paise": 0}))


async def journey(client, body_extra=None, mobile_only=True):
    address_id, _ = await ready_customer(client)
    if mobile_only:   # a customer who signed up with a mobile number only
        await get_db().users.update_one({"email": "riya@example.com"}, {"$set": {"phone": "+919876500001", "phone_verified_at": utcnow()},
                                                                           "$unset": {"email": "", "password_hash": ""}})
    body = {"address_id": address_id, "payment_method": "cod", **(body_extra or {})}
    total = (await client.post("/customer/checkout/preview", json=body)).json()["data"]["bill"]["total_paise"]
    placed = await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())}, json={**body, "expected_total_paise": total})
    assert placed.status_code == 201, placed.text
    order = placed.json()["data"]["order"]
    await client.post("/auth/logout")

    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    for action in ("accept", "preparing", "ready"):
        moved = await client.post(f"/admin/orders/{order['_id']}/{action}", json={"prep_time_min": 20})
        assert moved.status_code == 200, (action, moved.text)
    await client.post("/auth/logout")

    await make_partner(client)
    assert (await client.post("/auth/login", json=RIDER)).status_code == 200
    # Going online needs location sharing (partner rules from PR #3; older code ignores the location).
    await client.patch("/partner/status", json={"online": True, "location": {"latitude": 19.1176, "longitude": 72.9081}})
    assert (await client.post(f"/partner/orders/{order['_id']}/accept")).status_code == 200
    picked = await client.post(f"/partner/orders/{order['_id']}/picked-up")
    assert picked.status_code == 200, picked.text
    return order


async def test_mobile_only_customer_gets_the_code_and_delivery_completes(client):
    order = await journey(client)
    saved = await get_db().orders.find_one({"order_no": order["order_no"]})
    assert saved["status"] == "picked_up" and saved["delivery_otp_hash"] and saved["otp_attempts"] == 0
    message = await get_db().fake_outbox.find_one({"order_id": saved["_id"], "subject": "Delivery code"})
    assert message["to"] == "+919876500001"
    code = reveal_text(message["body"]).split(" is ")[1][:6]
    near = {"latitude": HIRANANDANI["latitude"], "longitude": HIRANANDANI["longitude"]}
    assert (await client.post(f"/partner/orders/{order['_id']}/deliver", json={"otp": "000000", **near})).status_code != 200
    done = await client.post(f"/partner/orders/{order['_id']}/deliver", json={"otp": code, **near})
    assert done.status_code == 200, done.text
    assert (await get_db().orders.find_one({"_id": saved["_id"]}))["status"] == "delivered"


async def test_gift_order_code_goes_to_the_recipient(client):
    order = await journey(client, {"recipient": {"name": "Maa", "phone": "9876543210"}, "gift_message": "Happy birthday!"},
                          mobile_only=False)
    message = await get_db().fake_outbox.find_one({"order_id": (await get_db().orders.find_one({"order_no": order["order_no"]}))["_id"],
                                                   "subject": "Delivery code"})
    assert message["to"] == "+919876543210"

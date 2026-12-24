"""Integration preview: customer (PR #4) + admin (main) + partner app (PR #3), through their real endpoints.

Only on the claude/integration-preview branch. Steps that cross Rahul's and Kanishk's work
are marked where they don't fit together yet."""
from uuid import uuid4

import pytest

from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from tests.conftest import ADMIN
from tests.test_customer_app import HIRANANDANI, ready_customer

pytestmark = pytest.mark.anyio
RIDER = {"email": "kavya.rider@example.com", "password": "kavya-strong-pass-1"}
PDF = ("id.pdf", b"%PDF-1.4\nfictional sample\n%%EOF", "application/pdf")


async def apply_as_partner(client):
    """Kanishk's real sign-up: start, profile, documents."""
    assert (await client.post("/partner/application/start", json={**RIDER, "name": "Kavya Rider"})).status_code == 201
    profile = {"phone": "9811133344", "date_of_birth": "2000-05-06", "vehicle_available": True}
    assert (await client.patch("/partner/application/profile", json=profile)).status_code == 200
    assert (await client.post("/partner/application/documents", files={"identity": PDF, "licence": PDF})).status_code == 201
    client.cookies.clear()
    return await get_db().users.find_one({"email": RIDER["email"]})


@pytest.mark.xfail(strict=True, reason="Rahul's approve needs partner.vehicle.{type,number}; Kanishk's sign-up only stores vehicle_available")
async def test_admin_can_approve_a_partner_who_signed_up_in_the_partner_app(client):
    applicant = await apply_as_partner(client)
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    decided = await client.post(f"/admin/ops/accounts/{applicant['_id']}/approve", json={"reason": "Documents checked"})
    assert decided.status_code == 200, decided.text


async def test_customer_admin_and_partner_app_complete_one_delivery(client):
    # Partner applies in Kanishk's app; until the approval mismatch is fixed, the approval itself is written directly.
    applicant = await apply_as_partner(client)
    await get_db().users.update_one({"_id": applicant["_id"]}, {"$set": {"status": "active", "partner.online": False,
                                                                          "partner.vehicle": {"type": "bike", "number": "MH01AB1234"}}})
    # Customer orders (cash).
    address_id, _ = await ready_customer(client)
    body = {"address_id": address_id, "payment_method": "cod"}
    total = (await client.post("/customer/checkout/preview", json=body)).json()["data"]["bill"]["total_paise"]
    order = (await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())},
                               json={**body, "expected_total_paise": total})).json()["data"]["order"]
    await client.post("/auth/logout")
    # Admin moves it to ready.
    await client.post("/auth/login", json=ADMIN)
    for action in ("accept", "preparing", "ready"):
        assert (await client.post(f"/admin/orders/{order['_id']}/{action}", json={"prep_time_min": 20})).status_code == 200
    await client.post("/auth/logout")
    # Partner signs in (this crashed before the public_user fix), goes online with location, sees the order,
    # claims it (Kanishk's rules), picks up, and delivers with the code.
    assert (await client.post("/auth/login", json=RIDER)).status_code == 200
    near = {"latitude": HIRANANDANI["latitude"], "longitude": HIRANANDANI["longitude"]}
    assert (await client.patch("/partner/status", json={"online": True, "location": {"latitude": 19.1176, "longitude": 72.9081}})).status_code == 200
    seen = (await client.get("/partner/orders/available")).json()["data"]
    assert any(o["number"] == order["order_no"] for o in seen)
    assert (await client.post(f"/partner/orders/{order['_id']}/accept")).status_code == 200
    assert (await client.post(f"/partner/orders/{order['_id']}/picked-up")).status_code == 200
    saved = await get_db().orders.find_one({"order_no": order["order_no"]})
    message = await get_db().fake_outbox.find_one({"order_id": saved["_id"], "subject": "Delivery code"})
    code = reveal_text(message["body"]).split(" is ")[1][:6]
    done = await client.post(f"/partner/orders/{order['_id']}/deliver", json={"otp": code, **near})
    assert done.status_code == 200, done.text
    assert done.json()["data"]["cash_to_collect_paise"] == total
    assert (await get_db().orders.find_one({"_id": saved["_id"]}))["status"] == "delivered"

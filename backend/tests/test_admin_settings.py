"""Platform settings tests on the disposable MongoDB replica set."""
import asyncio
from datetime import timedelta

import pytest
from bson import ObjectId

from app.db.mongo import get_db
from app.db.seed import seed
from app.routers import utcnow
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import customer_and_admin, seeded_order
from tests.test_customer_app import ready_customer, preview, place
from tests.test_meal_customization import add

pytestmark = pytest.mark.anyio
CUSTOMER = {"email": "riya@example.com", "password": "riya-password-123"}
URL = "/admin/settings"
HISTORY = "/admin/portal/settings/history"
QUERY = {"action": "settings.update", "target.id": "platform"}


async def read(client):
    response = await client.get(URL)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_settings_permissions_and_strict_validation(client):
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(HISTORY)).status_code == 401
    await sign_up_customer(client)
    assert (await client.patch(URL, json={"order_timeout_min": 20})).status_code == 403
    assert (await client.get(HISTORY)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    original = await read(client)
    for invalid in (
        {"new_zone": 2}, {"fees": {}}, {"fees": {"unknown": 2}},
        {"fees": {"platform_paise": -1}}, {"fees": {"platform_paise": True}},
        {"fees": {"platform_paise": 1.5}}, {"fees": {"platform_paise": "100"}},
        {"partner_rates": {"base_paise": 10_000_001}},
        {"default_pickup_address": {"line": "   "}},
        {"default_pickup_address": {"location": {"type": "Point", "coordinates": [181, 19]}}},
        {"default_pickup_address": {"location": {"type": "Point", "coordinates": [72, 91]}}},
        {"default_pickup_address": {"location": {"type": "Point", "coordinates": [True, 19]}}},
        {"order_timeout_min": 0}, {"otp_radius_m": 0}, {"complaint_window_hrs": 721},
        {"partner_cash_limit_paise": -1}, {"gst_pct": 18},
        {"order_timeout_min": 10, "reason": " "},
        {"order_timeout_min": 10, "expected_updated_at": "bad"},
    ):
        response = await client.patch(URL, json=invalid)
        assert response.status_code == 422, (invalid, response.text)
    assert await read(client) == original
    assert await get_db().audit_logs.count_documents(QUERY) == 0


async def test_partial_settings_update_history_noop_and_stale_revision(client):
    await customer_and_admin(client)
    before = await read(client)
    payload = {"fees": {"platform_paise": 850}, "reason": "Update demo platform charge",
               "expected_updated_at": before["updated_at"]}
    updated = await client.patch(URL, json=payload)
    assert updated.status_code == 200, updated.text
    after = updated.json()["data"]
    assert after["fees"] == {**before["fees"], "platform_paise": 850}
    assert after["updated_at"] != before["updated_at"]
    assert after["partner_rates"] == before["partner_rates"]
    assert (await client.patch(URL, json=payload)).status_code == 409
    noop = await client.patch(URL, json={**payload, "expected_updated_at": after["updated_at"]})
    assert noop.status_code == 200 and noop.json()["data"] == after
    history = (await client.get(HISTORY)).json()["data"]
    assert history["total"] == 1
    row = history["items"][0]
    assert row["reason"] == payload["reason"]
    assert row["before"]["fees"] == before["fees"]
    assert row["after"]["fees"] == after["fees"]
    assert row["actor_id"] == after["updated_by"]
    result = await client.patch(URL, json={"partner_rates": {"base_paise": 3300},
                                           "partner_cash_limit_paise": 150000})
    assert result.status_code == 200
    new = result.json()["data"]
    assert new["partner_rates"] == {**before["partner_rates"], "base_paise": 3300}
    assert new["partner_cash_limit_paise"] == 150000
    assert (await client.get(HISTORY)).json()["data"]["total"] == 2


async def test_concurrent_settings_updates_allow_only_one_revision(client):
    await customer_and_admin(client)
    before = await read(client)
    results = await asyncio.gather(*[
        client.patch(URL, json={"order_timeout_min": timeout, "reason": "Demo concurrent change",
                                "expected_updated_at": before["updated_at"]})
        for timeout in (11, 12)
    ])
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    assert await get_db().audit_logs.count_documents(QUERY) == 1


async def test_reseed_preserves_saved_platform_configuration(client):
    await customer_and_admin(client)
    result = await client.patch(URL, json={"order_timeout_min": 17, "fees": {"platform_paise": 999},
                                           "reason": "Preserve admin settings on reseed"})
    assert result.status_code == 200, result.text
    saved = await read(client)
    await seed()
    assert await read(client) == saved
    assert await get_db().settings.count_documents({"_id": "platform"}) == 1


async def test_settings_change_future_checkout_but_not_placed_order(client):
    address, meals = await ready_customer(client)
    old_bill = (await preview(client, address)).json()["data"]["bill"]
    result = await place(client, address, old_bill["total_paise"])
    assert result.status_code == 201, result.text
    oid = ObjectId(result.json()["data"]["order"]["_id"])
    db = get_db()
    old_order = await db.orders.find_one({"_id": oid})
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    response = await client.patch(URL, json={
        "fees": {"platform_paise": 700, "packaging_paise": 200, "min_delivery_paise": 3000,
                 "delivery_per_km_paise": 1000},
        "default_pickup_address": {"line": "Updated demo pickup", "location": {"type": "Point", "coordinates": [72.9052, 19.1197]}},
        "order_timeout_min": 12, "reason": "New checkout configuration",
    })
    assert response.status_code == 200, response.text
    assert (await client.post("/auth/login", json=CUSTOMER)).status_code == 200
    await add(client, meals["Margherita Pizza"]["_id"], {"Size": "Medium 10 inch"}, ["Olives"])
    await add(client, meals["Masala Dosa"]["_id"])
    quote = await preview(client, address)
    assert quote.status_code == 200, quote.text
    bill = quote.json()["data"]["bill"]
    assert bill["platform_fee_paise"] == 700
    assert bill["packaging_paise"] == 400
    assert bill["delivery_fee_paise"] == 3000
    assert bill["total_paise"] == old_bill["total_paise"] + 1600
    result = await place(client, address, bill["total_paise"])
    assert result.status_code == 201, result.text
    new_order = await db.orders.find_one({"_id": ObjectId(result.json()["data"]["order"]["_id"])})
    assert new_order["pickup_address"]["line"] == "Updated demo pickup"
    assert new_order["accept_by"] == new_order["created_at"] + timedelta(minutes=12)
    previous = await db.orders.find_one({"_id": oid})
    for key in ("bill", "pickup_address", "accept_by"):
        assert previous[key] == old_order[key]


async def test_moved_pickup_rechecks_saved_delivery_address(client):
    address, _ = await ready_customer(client)
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    change = await client.patch(URL, json={"default_pickup_address": {
        "line": "Moved demo pickup", "location": {"type": "Point", "coordinates": [77.2, 28.6]},
    }})
    assert change.status_code == 200, change.text
    assert (await client.post("/auth/login", json=CUSTOMER)).status_code == 200
    assert (await preview(client, address)).status_code == 422
    assert (await client.get("/customer/delivery-estimate")).status_code == 422
    assert (await place(client, address, 100)).status_code == 422
    assert await get_db().orders.count_documents({}) == 0


async def test_complaint_window_applies_to_previously_delivered_order(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "delivered")
    await db.orders.update_one({"_id": order}, {"$set": {"status_history.0.at": utcnow() - timedelta(hours=3)}})
    body = {"order_id": str(order), "type": "other", "description": "Demo food quality concern"}
    assert (await client.post("/auth/login", json=CUSTOMER)).status_code == 200
    assert (await client.post("/customer/complaints", json=body)).status_code == 409
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    assert (await client.patch(URL, json={"complaint_window_hrs": 4})).status_code == 200
    assert (await client.post("/auth/login", json=CUSTOMER)).status_code == 200
    response = await client.post("/customer/complaints", json=body)
    assert response.status_code == 201, response.text

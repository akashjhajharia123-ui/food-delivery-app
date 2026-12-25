"""Final admin regression tests: real FastAPI routes on the disposable replica set."""
import asyncio
from datetime import timedelta

import httpx
import pytest
from bson import ObjectId
from fastapi import HTTPException

from app import admin_operations
from app.core.config import settings
from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from app.main import app
from app.routers import new_doc, utcnow
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import assignment_partner, customer_and_admin, seeded_order
from tests.test_customer_app import HIRANANDANI, ready_customer, preview, place

pytestmark = pytest.mark.anyio
CUSTOMER = {"email": "riya@example.com", "password": "riya-password-123"}


async def login(client, credentials):
    result = await client.post("/auth/login", json=credentials)
    assert result.status_code == 200, result.text
    return result


async def test_all_admin_areas_require_admin_role(client):
    target = str(ObjectId())
    reads = [
        "/admin/portal/overview", "/admin/portal/catalog", "/admin/orders",
        "/admin/users?role=partner", "/admin/portal/customers",
        "/admin/portal/finance/overview", "/admin/portal/complaints",
        "/admin/portal/reviews", "/admin/settings", "/admin/portal/settings/history",
        "/admin/portal/audit-history", "/admin/portal/requests", "/admin/alerts",
        "/admin/db/explorer", "/admin/fake-outbox", f"/admin/media/files/{target}",
    ]
    writes = [
        ("/admin/settings", "PATCH", {"order_timeout_min": 15}),
        (f"/admin/orders/{target}/accept", "POST", {"prep_time_min": 20}),
        (f"/admin/ops/accounts/{target}/block", "POST", {"reason": "Test"}),
        (f"/admin/ops/refunds/{target}", "POST", {"amount_paise": 100, "reason": "Test"}),
        (f"/admin/cash/{target}/confirm", "POST", {"verified_amount_paise": 100, "expected_reference": "TEST", "reason": "Test"}),
    ]

    async def assert_denied(status):
        for path in reads:
            response = await client.get(path)
            assert response.status_code == status, (path, response.text)
        for path, method, body in writes:
            response = await client.request(method, path, json=body)
            assert response.status_code == status, (path, response.text)

    await assert_denied(401)
    await sign_up_customer(client)
    await assert_denied(403)
    _, rider = await assignment_partner("security-rider@example.com", "Security rider")
    await login(client, rider)
    await assert_denied(403)


async def test_admin_browser_origin_and_no_cache(client):
    await login(client, ADMIN)
    before = (await client.get("/admin/settings")).json()["data"]
    for headers in (
        {"Origin": "https://untrusted.invalid"},
        {"Origin": "null"},
        {"Referer": "https://untrusted.invalid/form"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        result = await client.patch("/admin/settings", json={"order_timeout_min": 90}, headers=headers)
        assert result.status_code == 403, result.text
        assert result.headers["cache-control"] == "no-store"
    response = await client.get("/admin/settings")
    assert response.json()["data"] == before
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    allowed = next((o for o in settings.cors_origin_list if o != "*"), "http://test")
    result = await client.patch("/admin/settings", json={"order_timeout_min": 11}, headers={"Origin": allowed})
    assert result.status_code == 200, result.text
    assert result.json()["data"]["order_timeout_min"] == 11


async def test_admin_logout_revokes_previous_token(client):
    response = await login(client, ADMIN)
    token = response.cookies.get("access_token")
    assert token
    assert "httponly" in response.headers["set-cookie"].lower()
    assert (await client.post("/auth/logout")).status_code == 200
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1",
                                 headers={"Cookie": "access_token=" + token}) as old:
        assert (await old.get("/admin/settings")).status_code == 401
    await login(client, ADMIN)
    assert (await client.get("/admin/settings")).status_code == 200
    assert await get_db().audit_logs.count_documents({"action": "auth.logout", "actor_role": "admin"}) == 1


async def test_admin_read_endpoints_do_not_expose_credentials(client):
    customer = await customer_and_admin(client)
    db = get_db()
    marker = "INTEGRATION_SECRET_SENTINEL"
    await db.users.update_one({"_id": customer}, {"$set": {
        "password_reset": {"token_hash": marker, "expires_at": utcnow() + timedelta(hours=1)},
    }})
    order = await seeded_order(customer, "placed")
    await db.orders.update_one({"_id": order}, {"$set": {
        "delivery_otp_hash": marker, "tracking_token_hash": marker,
    }})
    await db.fake_outbox.insert_one(new_doc(channel="sms", to="+919800000001",
        subject="Legacy test message", body=marker, encrypted=False, order_id=order))
    actor = await db.users.find_one({"role": "admin"})
    await db.audit_logs.insert_one(new_doc(actor_id=actor["_id"], action="legacy.test",
        target={"type": "orders", "id": order}, before={"password_hash": marker},
        after={"nested": [{"delivery_otp_hash": marker, "status": "placed"}]}))
    for path in ("/admin/users", "/admin/orders", "/admin/db/explorer", "/admin/fake-outbox",
                 "/admin/audit-logs", "/admin/portal/audit-history"):
        response = await client.get(path)
        assert response.status_code == 200, (path, response.text)
        assert marker not in response.text, path
    rows = (await client.get("/admin/orders")).json()["data"]
    assert any(r["_id"] == str(order) and r["status"] == "placed" for r in rows)
    explorer = (await client.get("/admin/db/explorer")).json()["data"]
    collections = {row["name"]: row for row in explorer["collections"]}
    for name in ("users", "orders", "audit_logs", "fake_outbox"):
        assert collections[name]["sample"] is None
    assert collections["menu_items"]["sample"]["name"]


async def test_audit_search_literal_and_pagination(client):
    await login(client, ADMIN)
    db = get_db()
    actor = await db.users.find_one({"role": "admin"})
    target = ObjectId()
    await db.audit_logs.insert_many([
        new_doc(actor_id=actor["_id"], actor_role="admin", action="legacy.test",
                target={"type": "orders", "id": target}, reason=f"Literal .* test {i}",
                before={"status": "placed"}, after={"status": "accepted"})
        for i in range(26)
    ])
    path = "/admin/portal/audit-history"
    first = (await client.get(path, params={"q": ".*", "page": 1})).json()["data"]
    second = (await client.get(path, params={"q": ".*", "page": 2})).json()["data"]
    assert first["total"] == second["total"] == 26 and len(first["items"]) == 25 and len(second["items"]) == 1
    assert set(row["_id"] for row in first["items"]).isdisjoint(row["_id"] for row in second["items"])
    assert (await client.get(path, params={"q": str(target)})).json()["data"]["total"] == 26
    assert (await client.get(path, params={"page": 0})).status_code == 422


async def test_legacy_admin_validation_rejects_bad_inputs(client):
    customer = await customer_and_admin(client)
    db = get_db()
    meal = await db.menu_items.find_one({"item_type": "meal"})
    path = f"/admin/menu-items/{meal['_id']}"
    for data in ({"price_paise": -1}, {"price_paise": True}, {"price_paise": "300"},
                 {"in_stock": "false"}, {"$set": {"in_stock": False}},
                 {"option_groups.0.name": "invalid path"}, {"category_ids": 42}):
        result = await client.patch(path, json=data)
        assert result.status_code == 422, (data, result.text)
    assert (await client.patch(path, json={"in_stock": not meal["in_stock"]})).status_code == 200
    assert (await client.post(f"/admin/users/{customer}/block", json={"reason": {"bad": "type"}})).status_code == 422
    result = await client.post("/admin/files", files={"file": ("fake.png", b"not an image", "image/png")})
    assert result.status_code == 415, result.text


async def test_order_status_rolls_back_audit_failure_and_concurrent_retry(client, monkeypatch):
    customer = await customer_and_admin(client)
    order = await seeded_order(customer, "placed")
    db = get_db()
    path = f"/admin/orders/{order}/accept"

    async def broken_audit(*args, **kwargs):
        raise HTTPException(503, "Simulated audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(admin_operations, "audit", broken_audit)
        response = await client.post(path, json={"prep_time_min": 20})
        assert response.status_code == 503, response.text
    saved = await db.orders.find_one({"_id": order})
    assert saved["status"] == "placed"
    assert await db.audit_logs.count_documents({"action": "orders.accept", "target.id": order}) == 0
    assert await db.notifications.count_documents({"user_id": customer, "title": "Order accepted"}) == 0

    results = await asyncio.gather(*(client.post(path, json={"prep_time_min": 20}) for _ in range(2)))
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    row = await db.audit_logs.find_one({"action": "orders.accept", "target.id": order})
    assert row["actor_role"] == "admin" and row["after"]["prep_time_min"] == 20
    assert await db.audit_logs.count_documents({"action": "orders.accept", "target.id": order}) == 1
    assert await db.notifications.count_documents({"user_id": customer, "title": "Order accepted"}) == 1


async def test_customer_admin_partner_cod_journey_deposit_and_refund(client):
    address, _ = await ready_customer(client)
    db = get_db()
    customer = await db.users.find_one({"email": CUSTOMER["email"]})
    quote = await preview(client, address)
    assert quote.status_code == 200, quote.text
    total = quote.json()["data"]["bill"]["total_paise"]
    placed = await place(client, address, total)
    assert placed.status_code == 201, placed.text
    order = ObjectId(placed.json()["data"]["order"]["_id"])

    await login(client, ADMIN)
    for action in ("accept", "preparing", "ready"):
        response = await client.post(f"/admin/orders/{order}/{action}", json={"prep_time_min": 20})
        assert response.status_code == 200, (action, response.text)

    rider, credentials = await assignment_partner("e2e-rider@example.com", "E2E rider")
    await login(client, credentials)
    assert (await client.post(f"/partner/orders/{order}/accept")).status_code == 200
    assert (await client.post(f"/partner/orders/{order}/picked-up")).status_code == 200
    # Read only the test recipient's simulated outbox, never a real SMS service.
    message = await db.fake_outbox.find_one({"order_id": order, "subject": "Delivery code"})
    assert message["to"] == customer["phone"]
    code = reveal_text(message["body"]).split(" is ")[1][:6]
    done = await client.post(f"/partner/orders/{order}/deliver", json={
        "otp": code, "latitude": HIRANANDANI["latitude"], "longitude": HIRANANDANI["longitude"],
    })
    assert done.status_code == 200, done.text
    assert (await db.orders.find_one({"_id": order}))["status"] == "delivered"
    assert await db.cash_ledger.count_documents({"order_id": order, "type": "collect"}) == 1
    assert await db.partner_earnings.count_documents({"order_id": order}) == 1
    deposit = {"amount_paise": total, "reference": "E2E-DEMO-DEPOSIT"}
    assert (await client.post("/partner/cash/deposit", json=deposit)).status_code == 200
    assert (await client.post("/partner/cash/deposit", json=deposit)).status_code == 200
    entry = await db.cash_ledger.find_one({"partner_id": rider, "type": "deposit"})
    await login(client, ADMIN)
    confirmed = await client.post(f"/admin/cash/{entry['_id']}/confirm", json={
        "verified_amount_paise": total, "expected_reference": deposit["reference"], "reason": "Verified demo receipt",
    })
    assert confirmed.status_code == 200, confirmed.text
    assert (await db.users.find_one({"_id": rider}))["partner"]["cash_in_hand_paise"] == 0
    assert await db.cash_ledger.count_documents({"partner_id": rider, "type": "deposit"}) == 1

    await login(client, CUSTOMER)
    complaint = await client.post("/customer/complaints", json={
        "order_id": str(order), "type": "quality", "description": "Test meal quality issue",
    })
    assert complaint.status_code == 201, complaint.text
    complaint_id = complaint.json()["data"]["_id"]
    await login(client, ADMIN)
    case = (await client.get(f"/admin/portal/complaints/{complaint_id}")).json()["data"]
    assert case["refund"]["eligible"]
    refund = {"amount_paise": 500, "reason": "Approved partial demo refund"}
    for _ in range(2):
        result = await client.post(f"/admin/ops/refunds/{complaint_id}", json=refund)
        assert result.status_code == 200, result.text
    assert (await db.users.find_one({"_id": customer["_id"]}))["wallet_balance_paise"] == 500
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 1
    report = (await client.get(f"/admin/portal/finance/orders/{order}")).json()["data"]
    assert report["reconciled"] and report["cash_collected_paise"] == total
    assert report["wallet_refunded_paise"] == 500

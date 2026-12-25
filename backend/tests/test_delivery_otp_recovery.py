"""Integration coverage for the admin recovery flow, using the simulated inbox."""
import asyncio
import hashlib
import re

import httpx
import pytest

from app.core.secure_fields import reveal_text
from app.db.mongo import get_db
from app.main import app
from app.routers import write_fake_message
from tests.test_admin_operations import (
    assignment_partner, assignment_snapshot, customer_and_admin, seeded_order, unassign_payload,
)
from tests.conftest import ADMIN

pytestmark = pytest.mark.anyio


async def assigned_ready_order(client, rider, gift=False):
    db = get_db()
    customer = await customer_and_admin(client)
    order = await seeded_order(customer, "ready")
    if gift:
        await db.orders.update_one({"_id": order}, {"$set": {
            "recipient": {"name": "Demo recipient", "phone": "+919800000099"},
        }})
    partner, credentials = await assignment_partner("otp-rider@example.com", "OTP Test Rider")
    assert (await rider.post("/auth/login", json=credentials)).status_code == 200
    assert (await rider.post(f"/partner/orders/{order}/accept")).status_code == 200
    return customer, order, partner


async def latest_delivery_code(order):
    db = get_db()
    current = (await db.orders.find_one({"_id": order}))["delivery_otp_hash"]
    messages = await db.fake_outbox.find(
        {"order_id": order, "subject": "Delivery code", "channel": "sms"},
    ).sort([("created_at", -1), ("_id", -1)]).to_list(20)
    for message in messages:
        assert message["encrypted"]
        body = reveal_text(message["body"])
        match = re.search(r"\bis (\d{6})\.", body)
        assert match
        if hashlib.sha256(match.group(1).encode()).hexdigest() == current:
            return match.group(1), body, message
    raise AssertionError("Missing message for the active delivery code")


async def delivery_input(order, otp):
    stored = await get_db().orders.find_one({"_id": order})
    longitude, latitude = stored["address"]["location"]["coordinates"]
    return {"otp": otp, "latitude": latitude, "longitude": longitude}


def rider_session():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1")


async def test_locked_delivery_reissued_and_old_code_rejected(client):
    db = get_db()
    async with rider_session() as rider:
        customer, order, partner = await assigned_ready_order(client, rider)
        assert (await rider.post(f"/partner/orders/{order}/picked-up")).status_code == 200
        old, _, _ = await latest_delivery_code(order)
        wrong = "000000" if old != "000000" else "111111"
        url = f"/partner/orders/{order}/deliver"
        for _ in range(5):
            response = await rider.post(url, json=await delivery_input(order, wrong))
            assert response.status_code == 400, response.text
        locked = await db.orders.find_one({"_id": order})
        assert locked["otp_locked"] is True and locked["otp_attempts"] == 5
        alert = {"order_id": order, "type": "otp_failed", "alert_status": "open"}
        assert await db.notifications.count_documents(alert) == 1
        assert (await rider.post(url, json=await delivery_input(order, old))).status_code == 409

        row = await assignment_snapshot(client, order)
        payload = unassign_payload(row, reason="Reviewed recipient-reported code problem")
        issue_url = f"/admin/ops/orders/{order}/reissue-delivery-otp"
        response = await client.post(issue_url, json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["data"] == {
            "status": "picked_up", "otp_attempts": 0, "otp_locked": False, "reissued": True,
        }
        fresh, body, _ = await latest_delivery_code(order)
        assert fresh != old
        final = await db.orders.find_one({"_id": order})
        assert not final["otp_locked"] and final["otp_attempts"] == 0
        assert final["status_history"] == locked["status_history"]
        assert await db.notifications.count_documents(alert) == 0
        assert await db.notifications.count_documents({"order_id": order, "type": "otp_failed", "alert_status": "handled"}) == 1
        audit = await db.audit_logs.find_one({"target.id": order, "action": "orders.reissue_delivery_otp"})
        assert audit["reason"] == payload["reason"]
        assert "delivery_otp_hash" not in audit["before"] and "code" not in audit["after"]
        assert await db.notifications.count_documents({"user_id": partner, "title": "Delivery verification reset"}) == 1
        assert await db.notifications.count_documents({"user_id": customer, "title": "New delivery code issued"}) == 1

        # Even a newer unrelated simulated SMS cannot replace the active code.
        await write_fake_message("sms", "riya@example.com", "Tracking update", "Unrelated demo message", order_id=order)
        assert (await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})).status_code == 200
        customer_order = (await client.get(f"/customer/orders/{order}")).json()["data"]
        assert customer_order["delivery_message"] == body and "delivery_otp_hash" not in customer_order
        rejected = await rider.post(url, json=await delivery_input(order, old))
        assert rejected.status_code == 400
        assert (await db.orders.find_one({"_id": order}))["otp_attempts"] == 1
        delivered = await rider.post(url, json=await delivery_input(order, fresh))
        assert delivered.status_code == 200, delivered.text
        assert (await db.orders.find_one({"_id": order}))["status"] == "delivered"
        assert await db.partner_earnings.count_documents({"order_id": order}) == 1
        assert await db.wallet_transactions.count_documents({"order_id": order}) == 1


async def test_reissue_permissions_ready_order_and_gift_recipient(client):
    unknown_url = "/admin/ops/orders/000000000000000000000001/reissue-delivery-otp"
    assert (await client.post(unknown_url, json={})).status_code == 401
    async with rider_session() as rider:
        _, order, _ = await assigned_ready_order(client, rider, gift=True)
        url = f"/admin/ops/orders/{order}/reissue-delivery-otp"
        snapshot = await assignment_snapshot(client, order)
        payload = unassign_payload(snapshot)
        assert (await client.post(url, json=payload)).status_code == 409
        assert (await client.post(url, json={**payload, "reason": "   "})).status_code == 422
        assert (await rider.post(url, json=payload)).status_code == 403
        assert (await rider.post(f"/partner/orders/{order}/picked-up")).status_code == 200
        old, _, original = await latest_delivery_code(order)
        assert original["to"] == "+919800000099"
        row = await assignment_snapshot(client, order)
        payload = unassign_payload(row)
        # An unlocked picked-up order may need a verified lost-code replacement.
        assert (await client.post(url, json=payload)).status_code == 200
        new, _, message = await latest_delivery_code(order)
        assert new != old and message["to"] == original["to"]
        admin_outbox = (await client.get("/admin/fake-outbox")).json()["data"]
        code_messages = [m for m in admin_outbox if m.get("order_id") == str(order)]
        assert code_messages and all(m["body"] == "Encrypted message; intended recipient can view it in their demo inbox." for m in code_messages)
        assert (await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})).status_code == 200
        assert (await client.post(url, json=payload)).status_code == 403


async def test_concurrent_reissue_same_reviewed_snapshot(client):
    db = get_db()
    async with rider_session() as rider:
        _, order, _ = await assigned_ready_order(client, rider)
        assert (await rider.post(f"/partner/orders/{order}/picked-up")).status_code == 200
        old, _, _ = await latest_delivery_code(order)
        row = await assignment_snapshot(client, order)
        payload = unassign_payload(row)
        url = f"/admin/ops/orders/{order}/reissue-delivery-otp"
        responses = await asyncio.gather(client.post(url, json=payload), client.post(url, json=payload))
        assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
        assert (await client.post(url, json=payload)).status_code == 409
        fresh, _, _ = await latest_delivery_code(order)
        assert fresh != old
        assert await db.fake_outbox.count_documents({"order_id": order, "subject": "Delivery code"}) == 2
        assert await db.audit_logs.count_documents({"target.id": order, "action": "orders.reissue_delivery_otp"}) == 1


async def test_reissue_and_correct_previous_code_race(client):
    db = get_db()
    async with rider_session() as rider:
        _, order, _ = await assigned_ready_order(client, rider)
        assert (await rider.post(f"/partner/orders/{order}/picked-up")).status_code == 200
        old, _, _ = await latest_delivery_code(order)
        row = await assignment_snapshot(client, order)
        payload = unassign_payload(row)
        deliver_url = f"/partner/orders/{order}/deliver"
        issue, deliver = await asyncio.gather(
            client.post(f"/admin/ops/orders/{order}/reissue-delivery-otp", json=payload),
            rider.post(deliver_url, json=await delivery_input(order, old)),
        )
        assert (issue.status_code, deliver.status_code) in ((200, 409), (200, 400), (409, 200)), (issue.text, deliver.text)
        final = await db.orders.find_one({"_id": order})
        if issue.status_code == 200:
            assert final["status"] == "picked_up"
            fresh, _, _ = await latest_delivery_code(order)
            assert fresh != old
            done = await rider.post(deliver_url, json=await delivery_input(order, fresh))
            assert done.status_code == 200, done.text
        else:
            assert final["status"] == "delivered"
        assert (await db.orders.find_one({"_id": order}))["status"] == "delivered"
        assert await db.partner_earnings.count_documents({"order_id": order}) == 1

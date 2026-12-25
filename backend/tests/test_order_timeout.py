"""Record deadlines via the customer API and test expiration on the disposable database."""
import asyncio
from datetime import timedelta, timezone
from uuid import uuid4

import pytest
from bson import ObjectId

from app.db.mongo import get_db
from app.order_timeout import SYSTEM_ACTOR_ID, run_order_timeout_worker, sweep_expired_orders
from app.routers import utcnow
from tests.conftest import ADMIN
from tests.test_admin_operations import customer_and_admin, seeded_order
from tests.test_customer_app import ready_customer, place, preview

pytestmark = pytest.mark.anyio


async def test_checkout_deadline_snapshot_and_worker_wallet_refund(client):
    db = get_db()
    address, _ = await ready_customer(client, wallet=100000)
    await db.settings.update_one({"_id": "platform"}, {"$set": {"order_timeout_min": 3}})
    total = (await preview(client, address, "wallet", tip=500)).json()["data"]["bill"]["total_paise"]
    key = str(uuid4())
    response = await place(client, address, total, "wallet", tip=500, key=key)
    assert response.status_code == 201, response.text
    order_id = ObjectId(response.json()["data"]["order"]["_id"])
    order = await db.orders.find_one({"_id": order_id})
    assert order["accept_by"] == order["created_at"] + timedelta(minutes=3)
    assert (await client.get("/customer/wallet")).json()["data"]["balance_paise"] == 100000 - total - 500

    # Existing order keeps its original deadline after an admin setting change.
    await db.settings.update_one({"_id": "platform"}, {"$set": {"order_timeout_min": 20}})
    retry = await place(client, address, total, "wallet", tip=500, key=key)
    assert retry.status_code == 201 and retry.json()["data"]["replayed"]
    assert (await db.orders.find_one({"_id": order_id}))["accept_by"] == order["accept_by"]

    # Simulate time passing without making a test sleep for minutes.
    await db.orders.update_one({"_id": order_id}, {"$set": {"accept_by": utcnow() - timedelta(seconds=1)}})
    results = await asyncio.gather(sweep_expired_orders(), sweep_expired_orders())
    assert sum(results) == 1
    final = await db.orders.find_one({"_id": order_id})
    assert final["status"] == "cancelled" and final["cancelled_by"] == "timeout"
    assert final["refund_paise"] == total + 500 and final["payment"]["status"] == "refunded"
    assert (await client.get("/customer/wallet")).json()["data"]["balance_paise"] == 100000
    assert await db.wallet_transactions.count_documents({"order_id": order_id, "reason": "refund"}) == 1
    assert await sweep_expired_orders() == 0
    audit = await db.audit_logs.find_one({"action": "orders.timeout", "target.id": order_id})
    assert audit["actor_id"] == SYSTEM_ACTOR_ID and audit["actor_role"] == "system"
    assert await db.notifications.count_documents({"order_id": order_id, "title": "Order timed out"}) == 1
    # A customer pressing Cancel after timeout receives the same result without a duplicate credit.
    again = await client.post(f"/customer/orders/{order_id}/cancel")
    assert again.status_code == 200 and again.json()["data"]["replayed"]
    assert await db.wallet_transactions.count_documents({"order_id": order_id, "reason": "refund"}) == 1


async def test_scheduled_order_acceptance_starts_at_placement(client):
    address, _ = await ready_customer(client)
    db = get_db()
    await db.settings.update_one({"_id": "platform"}, {"$set": {"order_timeout_min": 4}})
    ist = timezone(timedelta(hours=5, minutes=30))
    tomorrow_noon = (utcnow().astimezone(ist) + timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0,
    )
    total = (await preview(client, address)).json()["data"]["bill"]["total_paise"]
    response = await client.post("/customer/orders", headers={"Idempotency-Key": str(uuid4())}, json={
        "address_id": address, "payment_method": "cod", "expected_total_paise": total,
        "scheduled_for": tomorrow_noon.isoformat(),
    })
    assert response.status_code == 201, response.text
    order = await db.orders.find_one({"_id": ObjectId(response.json()["data"]["order"]["_id"])})
    assert order["accept_by"] == order["created_at"] + timedelta(minutes=4)
    assert order["accept_by"] < order["scheduled_for"]


async def test_expiry_guards_legacy_and_accepted_orders_and_cod(client):
    customer = await customer_and_admin(client)
    db = get_db()
    past, future = utcnow() - timedelta(minutes=1), utcnow() + timedelta(minutes=5)
    legacy = await seeded_order(customer, "placed")
    accepted = await seeded_order(customer, "accepted")
    fresh = await seeded_order(customer, "placed")
    cod = await seeded_order(customer, "placed")
    for order, deadline in ((accepted, past), (fresh, future), (cod, past)):
        await db.orders.update_one({"_id": order}, {"$set": {"accept_by": deadline}})
    await db.orders.update_one({"_id": cod}, {"$set": {
        "payment": {"method": "cod", "wallet_used_paise": 0, "to_collect_paise": 10000, "status": "pending"},
    }})
    await db.wallet_transactions.delete_many({"order_id": cod})
    assert (await client.post(f"/admin/orders/{cod}/accept", json={"prep_time_min": 20})).status_code == 409
    assert (await client.post(f"/admin/orders/{fresh}/accept", json={"prep_time_min": 20})).status_code == 200
    for invalid in (0, -1, True, 1.5, 1441):
        assert (await client.patch("/admin/settings", json={"order_timeout_min": invalid})).status_code == 422
    assert (await client.patch("/admin/settings", json={"order_timeout_min": 10})).status_code == 200

    assert await sweep_expired_orders() == 1
    for oid, expected in ((legacy, "placed"), (accepted, "accepted"), (fresh, "accepted"), (cod, "cancelled")):
        assert (await db.orders.find_one({"_id": oid}))["status"] == expected
    final = await db.orders.find_one({"_id": cod})
    assert final["refund_paise"] == 0 and final["payment"]["status"] == "cancelled"
    assert await db.wallet_transactions.count_documents({"order_id": cod}) == 0
    assert (await client.post(f"/admin/orders/{legacy}/accept", json={"prep_time_min": 20})).status_code == 200


async def test_mismatched_wallet_creates_one_alert_and_does_not_block_other_orders(client):
    customer = await customer_and_admin(client)
    db = get_db()
    bad = await seeded_order(customer, "placed")
    good = await seeded_order(customer, "placed")
    past = utcnow() - timedelta(minutes=1)
    await db.orders.update_many({"_id": {"$in": [bad, good]}}, {"$set": {"accept_by": past}})
    await db.wallet_transactions.update_one({"order_id": bad}, {"$set": {"amount_paise": 50}})

    assert await sweep_expired_orders() == 1
    assert await sweep_expired_orders() == 0
    assert (await db.orders.find_one({"_id": bad}))["status"] == "placed"
    assert (await db.orders.find_one({"_id": good}))["status"] == "cancelled"
    assert await db.wallet_transactions.count_documents({"order_id": bad, "reason": "refund"}) == 0
    query = {"order_id": bad, "type": "order_timeout_refund_issue", "alert_status": "open"}
    assert await db.notifications.count_documents(query) == 1
    # After a verified correction the next sweep can safely cancel and close the alert.
    await db.wallet_transactions.update_one({"order_id": bad}, {"$set": {"amount_paise": 10000}})
    assert await sweep_expired_orders() == 1
    assert await db.notifications.count_documents(query) == 0
    assert await db.wallet_transactions.count_documents({"order_id": bad, "reason": "refund"}) == 1


async def test_worker_runs_immediately_and_stops_cleanly(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "placed")
    await db.orders.update_one({"_id": order}, {"$set": {"accept_by": utcnow() - timedelta(seconds=1)}})
    task = asyncio.create_task(run_order_timeout_worker())
    try:
        async def wait_for_cancellation():
            while True:
                if (await db.orders.find_one({"_id": order}))["status"] == "cancelled":
                    return
                await asyncio.sleep(0.05)
        await asyncio.wait_for(wait_for_cancellation(), timeout=10)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert task.done()
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 1


async def test_timeout_races_customer_cancellation_without_duplicate_refund(client):
    db = get_db()
    address, _ = await ready_customer(client, wallet=100000)
    total = (await preview(client, address, "wallet")).json()["data"]["bill"]["total_paise"]
    response = await place(client, address, total, "wallet")
    assert response.status_code == 201, response.text
    order = ObjectId(response.json()["data"]["order"]["_id"])
    await db.orders.update_one({"_id": order}, {"$set": {"accept_by": utcnow() - timedelta(seconds=1)}})
    _, customer_cancel = await asyncio.gather(
        sweep_expired_orders(), client.post(f"/customer/orders/{order}/cancel"),
    )
    assert customer_cancel.status_code in (200, 409), customer_cancel.text
    final = await db.orders.find_one({"_id": order})
    assert final["status"] == "cancelled" and final["cancelled_by"] in ("customer", "timeout")
    assert final["refund_paise"] == total
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 1
    assert (await client.get("/customer/wallet")).json()["data"]["balance_paise"] == 100000

"""Admin customer directory, history, and non-destructive deletion review."""
import pytest
from bson import ObjectId
from uuid import uuid4

from app.db.mongo import get_db
from app.routers import new_doc, utcnow
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import customer_and_admin, seeded_order, complaint_for, assignment_partner

pytestmark = pytest.mark.anyio


async def report(client, customer):
    response = await client.get(f"/admin/portal/customers/{customer}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_customer_directory_pagination_search_and_permissions(client):
    url = "/admin/portal/customers"
    assert (await client.get(url)).status_code == 401
    await sign_up_customer(client)
    assert (await client.get(url)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    db = get_db()
    customer = await db.users.find_one({"email": "riya@example.com"})
    for index in range(26):
        await db.users.insert_one(new_doc(
            name=f"Directory sample {index}", email=f"directory{index}@example.com",
            role="customer", status="blocked" if index == 0 else "active",
            password_hash="test-only-placeholder", wallet_balance_paise=0,
        ))
    await assignment_partner("rider@example.com", "Directory rider")
    a = await client.get(url, params={"q": "Directory sample", "page": 1})
    b = await client.get(url, params={"q": "Directory sample", "page": 2})
    assert a.status_code == b.status_code == 200, (a.text, b.text)
    first, second = a.json()["data"], b.json()["data"]
    assert first["total"] == second["total"] == 26
    assert len(first["rows"]) == 25 and len(second["rows"]) == 1
    assert not {r["_id"] for r in first["rows"]}.intersection(r["_id"] for r in second["rows"])
    assert all("password_hash" not in r for r in first["rows"])
    found = (await client.get(url, params={"q": "RIYA@EXAMPLE.COM"})).json()["data"]
    assert [r["_id"] for r in found["rows"]] == [str(customer["_id"])]
    assert (await client.get(url, params={"q": ".*"})).json()["data"]["total"] == 0
    assert (await client.get(url, params={"q": "Directory sample", "status": "blocked"})).json()["data"]["total"] == 1
    assert (await client.get(url, params={"page": 0})).status_code == 422


async def test_customer_history_scoped_and_secret_free(client):
    customer = await customer_and_admin(client)
    db = get_db()
    rider, _ = await assignment_partner("other@example.com", "Other")
    other = (await db.users.insert_one(new_doc(
    name="Other Customer",
    role="customer",
    status="active",
    email="other-customer@example.com",
    password_hash="test-only-placeholder",
    wallet_balance_paise=0,
))).inserted_id
    own = await seeded_order(customer, "delivered")
    await seeded_order(other, "placed")
    await db.orders.update_one({"_id": own}, {"$set": {
        "delivery_otp_hash": "secret-hash", "client_key": str(uuid4()),
        "tracking_token_hash": "tracking-secret",
    }})
    detail = await report(client, customer)
    assert detail["order_count"] == 1 and detail["orders"][0]["_id"] == str(own)
    assert "password_hash" not in detail["account"]
    assert "addresses" not in detail["account"]
    for secret in ("delivery_otp_hash", "tracking_token_hash", "client_key", "address"):
        assert secret not in detail["orders"][0]
    assert detail["checks"]["active_orders"] == 0
    assert (await client.get(f"/admin/portal/customers/{rider}")).status_code == 404
    assert (await client.get(f"/admin/portal/customers/{ObjectId()}")).status_code == 404
    assert (await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})).status_code == 200
    assert (await client.get(f"/admin/portal/customers/{customer}")).status_code == 403


async def test_deletion_readiness_detects_funds_and_open_cases(client):
    customer = await customer_and_admin(client)
    db = get_db()
    active = await seeded_order(customer, "placed")
    cancelled = await seeded_order(customer, "cancelled")  # charged but not refunded
    delivered = await seeded_order(customer, "delivered")
    complaint = await complaint_for(customer, delivered)
    rider, _ = await assignment_partner("reporter@example.com", "Reporter")
    await db.complaints.insert_one(new_doc(
        ticket_no="PARTNER-"+str(uuid4()), order_id=delivered, raised_by=rider,
        raised_by_role="partner", type="other", status="open",
    ))
    await db.users.update_one({"_id": customer}, {"$set": {"wallet_balance_paise": 2500}})
    checks = (await report(client, customer))["checks"]
    assert checks["active_orders"] == 1 and checks["open_complaints"] == 2
    assert checks["refund_discrepancies"] == 1 and checks["wallet_balance_paise"] == 2500
    assert checks["refund_examples"][0]["_id"] == str(cancelled)
    assert len(checks["blockers"]) == 4
    assert not checks["checks_clear"] and not checks["can_complete_deletion"]
    # An approved refund without a matching wallet credit is a second discrepancy,
    # even if the complaint has been marked solved.
    await db.complaints.update_one({"_id": complaint}, {"$set": {
        "status": "solved", "decision": {"action": "refund", "refund_paise": 1000,
                                       "by": rider, "at": utcnow()},
    }})
    checks = (await report(client, customer))["checks"]
    assert checks["refund_discrepancies"] == 2 and checks["open_complaints"] == 1
    assert (await client.post(f"/admin/ops/accounts/{customer}/block", json={"reason": "Test"})).status_code == 409
    assert await db.orders.find_one({"_id": active, "status": "placed"})
    result = await client.post(f"/admin/ops/orders/{active}/cancel", json={"reason": "Test reconciled cancellation"})
    assert result.status_code == 200, result.text
    checks = (await report(client, customer))["checks"]
    assert checks["active_orders"] == 0
    assert checks["refund_discrepancies"] == 2  # the fully credited cancellation is clear


async def test_customer_request_review_records_checks_without_erasing_or_moving_money(client):
    await sign_up_customer(client)
    db = get_db()
    customer = await db.users.find_one({"email": "riya@example.com"})
    response = await client.post("/customer/account/deletion")
    assert response.status_code == 201, response.text
    request_id = response.json()["data"]["_id"]
    url = f"/admin/portal/requests/{request_id}"
    assert (await client.get(url+"/review")).status_code == 403
    assert (await client.post(url+"/record-checks", json={"reason": "Forbidden"})).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    before = await db.users.find_one({"_id": customer["_id"]})
    report_response = await client.get(url+"/review")
    assert report_response.status_code == 200, report_response.text
    assert report_response.json()["data"]["request"]["status"] == "pending"
    assert (await client.post(url+"/record-checks", json={"reason": "Not reviewed"})).status_code == 409
    assert (await client.post(f"/admin/media/requests/{request_id}/review", json={"reason": "Start review"})).status_code == 200
    assert (await client.post(url+"/record-checks", json={"reason": "   "})).status_code == 422
    n = await db.wallet_transactions.count_documents({"user_id": customer["_id"]})
    result = await client.post(url+"/record-checks", json={"reason": "Checked customer records"})
    assert result.status_code == 200, result.text
    assert result.json()["data"]["checks_clear"] and not result.json()["data"]["can_complete_deletion"]
    assert await db.users.find_one({"_id": customer["_id"]}) == before
    assert await db.wallet_transactions.count_documents({"user_id": customer["_id"]}) == n
    entry = await db.audit_logs.find_one({"target.id": ObjectId(request_id), "action": "data_requests.check"})
    assert entry["after"]["checks_clear"] is True and entry["after"]["status"] == "in_review"
    review = (await client.get(url+"/review")).json()["data"]
    assert review["request"]["status"] == "in_review"
    assert any(a["action"] == "data_requests.check" for a in review["history"])
    # A later order must invalidate the earlier clear snapshot. Recording a
    # new review is allowed, but completion is never enabled.
    await seeded_order(customer["_id"], "placed")
    again = await client.post(url+"/record-checks", json={"reason": "Rechecked after new order"})
    assert again.status_code == 200, again.text
    assert again.json()["data"]["active_orders"] == 1
    assert not again.json()["data"]["checks_clear"]
    assert (await client.post(f"/admin/media/requests/{request_id}/reject", json={"reason": "Customer withdrew request"})).status_code == 200
    assert (await client.post(url+"/record-checks", json={"reason": "Already rejected"})).status_code == 409
    assert await db.notifications.find_one({"user_id": customer["_id"], "title": "Account request rejected"})


async def test_customer_account_actions_visible_in_history(client):
    customer = await customer_and_admin(client)
    url = f"/admin/ops/accounts/{customer}"
    assert (await client.post(url+"/block", json={"reason": "Demo account investigation"})).status_code == 200
    blocked = await report(client, customer)
    assert blocked["account"]["status"] == "blocked"
    assert blocked["account"]["block_reason"] == "Demo account investigation"
    assert (await client.post(url+"/unblock", json={"reason": "Investigation resolved"})).status_code == 200
    active = await report(client, customer)
    assert active["account"]["status"] == "active"
    assert {x["action"] for x in active["action_history"]} == {"users.block", "users.unblock"}

"""Admin complaint and review workflows on the disposable MongoDB database."""
import asyncio
from uuid import uuid4

import pytest
from bson import ObjectId
from gridfs import AsyncGridFSBucket

from app.db.mongo import get_db
from app.routers import new_doc, utcnow
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import assignment_partner, customer_and_admin, seeded_order, complaint_for
from tests.test_admin_media import PNG

pytestmark = pytest.mark.anyio
CUSTOMER = {"email": "riya@example.com", "password": "riya-password-123"}


async def case_detail(client, complaint):
    result = await client.get(f"/admin/portal/complaints/{complaint}")
    assert result.status_code == 200, result.text
    return result.json()["data"]


async def partner_case(partner, order):
    return (await get_db().complaints.insert_one(new_doc(
        ticket_no="RIDER-"+str(uuid4()), raised_by=partner, raised_by_role="partner",
        order_id=order, type="delivery_issue", status="open",
        description="Demo issue on delivery", photo_file_ids=[],
    ))).inserted_id


async def test_support_queue_search_filters_and_permissions(client):
    url = "/admin/portal/complaints"
    assert (await client.get(url)).status_code == 401
    await sign_up_customer(client)
    assert (await client.get(url)).status_code == 403
    db = get_db()
    customer = (await db.users.find_one({"email": CUSTOMER["email"]}))["_id"]
    order = await seeded_order(customer, "placed")
    response = await client.post("/customer/complaints", json={
        "order_id": str(order), "type": "late", "description": "Demo delay in the preparation of my order",
    })
    assert response.status_code == 201, response.text
    complaint = response.json()["data"]["_id"]
    partner, _ = await assignment_partner("case-rider@example.com", "Support Rider")
    other = await seeded_order(customer, "ready")
    await db.orders.update_one({"_id": other}, {"$set": {"partner_id": partner}})
    partner_complaint = await partner_case(partner, other)
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    result = (await client.get(url, params={"status": "open", "reporter": "partner"})).json()["data"]
    assert result["total"] == 1 and result["rows"][0]["_id"] == str(partner_complaint)
    order_no = (await db.orders.find_one({"_id": order}))["order_no"]
    result = (await client.get(url, params={"reporter": "customer", "q": order_no})).json()["data"]
    assert result["total"] == 1 and result["rows"][0]["_id"] == complaint
    assert "password_hash" not in result["rows"][0]["person"]
    assert (await client.get(url, params={"page": 0})).status_code == 422
    assert (await client.get(url, params={"q": ".*"})).json()["data"]["total"] == 0


async def test_real_customer_photo_requires_scoped_review_then_partial_refund(client):
    await sign_up_customer(client)
    db = get_db()
    customer = (await db.users.find_one({"email": CUSTOMER["email"]}))["_id"]
    order = await seeded_order(customer, "delivered")
    response = await client.post("/customer/complaints", json={
        "order_id": str(order), "type": "wrong_item", "description": "Demo incorrect food delivered",
    })
    assert response.status_code == 201, response.text
    complaint = response.json()["data"]["_id"]
    response = await client.post(f"/customer/complaints/{complaint}/photos",
                                 files={"file": ("demo.png", PNG, "image/png")})
    assert response.status_code == 201, response.text
    file_id = (await db.complaints.find_one({"_id": ObjectId(complaint)}))["photo_file_ids"][0]
    evidence_url = f"/admin/portal/complaints/{complaint}/evidence/{file_id}"
    assert (await client.get(evidence_url)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    detail = await case_detail(client, complaint)
    assert detail["evidence"][0]["valid"] and not detail["evidence"][0]["viewed"]
    assert not detail["refund"]["eligible"]
    payload = {"amount_paise": 2000, "reason": "Verified incorrect item"}
    url = f"/admin/ops/refunds/{complaint}"
    assert (await client.post(url, json=payload)).status_code == 409
    # Generic file access is not evidence review for this specific complaint.
    assert (await client.get(f"/admin/media/files/{file_id}")).status_code == 200
    assert not (await case_detail(client, complaint))["refund"]["eligible"]
    assert (await client.get(f"/admin/portal/complaints/{complaint}/evidence/{ObjectId()}")).status_code == 404
    preview = await client.get(evidence_url)
    assert preview.status_code == 200 and preview.content == PNG
    assert preview.headers["cache-control"] == "no-store"
    detail = await case_detail(client, complaint)
    assert detail["evidence"][0]["viewed"] and detail["refund"]["eligible"]
    assert detail["refund"]["remaining_paise"] == 9000
    response = await client.post(url, json=payload)
    assert response.status_code == 200, response.text
    response = await client.post(url, json=payload)
    assert response.status_code == 200 and response.json()["data"]["replayed"]
    final = await case_detail(client, complaint)
    assert final["complaint"]["status"] == "solved"
    assert final["complaint"]["resolution"] == payload["reason"]
    assert final["refund"]["remaining_paise"] == 7000 and not final["refund"]["eligible"]
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 1
    assert await db.notifications.count_documents({"user_id": customer, "title": "Demo wallet refund"}) == 1


async def test_wrong_owner_evidence_cannot_be_previewed_or_refunded(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "delivered")
    complaint = await complaint_for(customer, order)
    other, _ = await assignment_partner("wrong-photo-owner@example.com", "Other")
    grid_id = await AsyncGridFSBucket(db).upload_from_stream("demo.png", PNG, metadata={
        "owner_id": other, "kind": "complaint_photo", "private": True, "contentType": "image/png",
    })
    file_id = (await db.files.insert_one(new_doc(
        filename="demo.png", contentType="image/png", length=len(PNG), gridfs_id=grid_id,
        metadata={"owner_id": customer, "kind": "complaint_photo", "private": True},
    ))).inserted_id
    await db.complaints.update_one({"_id": complaint}, {"$set": {"photo_file_ids": [file_id]}})
    detail = await case_detail(client, complaint)
    assert not detail["evidence"][0]["valid"] and not detail["refund"]["eligible"]
    assert (await client.get(f"/admin/portal/complaints/{complaint}/evidence/{file_id}")).status_code == 409
    assert (await client.post(f"/admin/ops/refunds/{complaint}", json={"amount_paise": 100, "reason": "Invalid"})).status_code == 409
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 0
    # Invalid evidence does not strand a reviewed case; reasoned rejection
    # remains possible without reading another person's photo.
    response = await client.post(f"/admin/complaints/{complaint}/decide", json={
        "action": "reject", "note": "Investigation could not establish the claim", "refund_paise": 0,
    })
    assert response.status_code == 200, response.text
    assert await db.notifications.find_one({"user_id": customer, "title": "Support request rejected"})


async def test_partner_issue_resolution_preserves_order_and_financial_state(client):
    customer = await customer_and_admin(client)
    db = get_db()
    rider, credentials = await assignment_partner("issue-rider@example.com", "Issue Rider")
    other, _ = await assignment_partner("unrelated-rider@example.com", "Unrelated")
    order = await seeded_order(customer, "ready")
    # Simulate the existing claim history retained after an admin unassignment.
    await db.orders.update_one({"_id": order}, {"$push": {"status_history": {
        "status": "ready", "at": utcnow(), "by_user_id": rider, "by_role": "partner",
    }}})
    issue = await partner_case(rider, order)
    unrelated = await partner_case(other, order)
    detail = await case_detail(client, issue)
    assert detail["reporter_role"] == "partner" and detail["can_resolve"]
    assert not detail["refund"]["eligible"] and not detail["can_replace"]
    assert not (await case_detail(client, unrelated))["can_resolve"]
    path = f"/admin/portal/complaints/{issue}/resolve"
    assert (await client.post(f"/admin/portal/complaints/{unrelated}/resolve", json={"reason": "Invalid link"})).status_code == 409
    assert (await client.post(f"/admin/ops/refunds/{issue}", json={"amount_paise": 100, "reason": "Not a customer"})).status_code == 409
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    assert (await client.post(path, json={"reason": "Self resolution"})).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    before = await db.orders.find_one({"_id": order})
    ledger_count = await db.wallet_transactions.count_documents({"order_id": order})
    response = await client.post(path, json={"reason": "Assigned partner removed; issue investigated"})
    assert response.status_code == 200, response.text
    assert (await client.post(path, json={"reason": "Repeat"})).status_code == 409
    closed = await db.complaints.find_one({"_id": issue})
    assert closed["status"] == "solved" and "decision" not in closed and closed["resolution"]
    assert await db.orders.find_one({"_id": order}) == before
    assert await db.wallet_transactions.count_documents({"order_id": order}) == ledger_count
    assert await db.notifications.count_documents({"user_id": rider, "title": "Support request resolved"}) == 1
    assert await db.audit_logs.count_documents({"target.id": issue, "action": "complaints.resolve"}) == 1


async def test_customer_cod_full_refund_requires_matching_collection(client):
    customer = await customer_and_admin(client)
    db = get_db()
    rider, _ = await assignment_partner("cod-support@example.com", "COD Support")
    order = await seeded_order(customer, "delivered")
    await db.wallet_transactions.delete_many({"order_id": order})
    await db.orders.update_one({"_id": order}, {"$set": {"partner_id": rider, "payment": {
        "method": "cod", "wallet_used_paise": 0, "to_collect_paise": 10000, "status": "paid",
    }}})
    complaint = await complaint_for(customer, order)
    path = f"/admin/ops/refunds/{complaint}"
    payload = {"amount_paise": 9000, "reason": "Full eligible demo refund"}
    assert (await client.post(path, json=payload)).status_code == 409
    await db.cash_ledger.insert_one(new_doc(
        partner_id=rider, type="collect", amount_paise=9500, balance_after_paise=9500, order_id=order,
    ))
    assert (await client.post(path, json=payload)).status_code == 409
    await db.cash_ledger.update_one({"order_id": order, "type": "collect"},
                                   {"$set": {"amount_paise": 10000, "balance_after_paise": 10000}})
    detail = await case_detail(client, complaint)
    assert detail["refund"]["eligible"] and detail["refund"]["remaining_paise"] == 9000
    assert (await client.post(path, json={**payload, "amount_paise": 9001})).status_code == 409
    response = await client.post(path, json=payload)
    assert response.status_code == 200, response.text
    assert (await db.users.find_one({"_id": customer}))["wallet_balance_paise"] == 9000
    assert (await db.orders.find_one({"_id": order}))["refund_paise"] == 9000
    assert not (await case_detail(client, complaint))["refund"]["eligible"]


async def test_refund_rejects_wallet_ledger_mismatch_before_crediting(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "delivered")
    complaint = await complaint_for(customer, order)
    path = f"/admin/ops/refunds/{complaint}"
    payload = {"amount_paise": 1000, "reason": "Demo claim"}
    await db.wallet_transactions.update_one({"order_id": order, "reason": "order_payment"},
                                          {"$set": {"amount_paise": 9999}})
    assert (await client.post(path, json=payload)).status_code == 409
    await db.wallet_transactions.update_one({"order_id": order, "reason": "order_payment"},
                                          {"$set": {"amount_paise": 10000}})
    await db.orders.update_one({"_id": order}, {"$set": {"refund_paise": 1000}})
    assert (await client.post(path, json=payload)).status_code == 409
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 0
    assert (await db.complaints.find_one({"_id": complaint}))["status"] == "open"


async def test_nonfinancial_replacement_reason_and_concurrent_decision(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "delivered")
    complaint = await complaint_for(customer, order)
    path = f"/admin/complaints/{complaint}/decide"
    assert (await client.post(path, json={"action": "replacement", "note": "   "})).status_code == 422
    assert (await client.post(path, json={"action": "replacement", "note": "Demo", "refund_paise": 10})).status_code == 422
    before = await db.orders.find_one({"_id": order})
    results = await asyncio.gather(*[client.post(path, json={
        "action": "replacement", "note": "Customer agreed to recorded replacement arrangement",
    }) for _ in range(2)])
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    closed = await db.complaints.find_one({"_id": complaint})
    assert closed["status"] == "solved" and closed["decision"]["action"] == "replacement"
    assert closed["decision"]["refund_paise"] == 0
    assert await db.orders.find_one({"_id": order}) == before
    assert await db.wallet_transactions.count_documents({"order_id": order, "reason": "refund"}) == 0
    assert await db.audit_logs.count_documents({"target.id": complaint, "action": "complaints.replacement"}) == 1
    assert await db.notifications.count_documents({"user_id": customer, "title": "Support request resolved"}) == 1


async def test_review_filters_legacy_hide_and_restore_notification(client):
    url = "/admin/portal/reviews"
    assert (await client.get(url)).status_code == 401
    await sign_up_customer(client)
    assert (await client.get(url)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    db = get_db()
    customer = (await db.users.find_one({"email": CUSTOMER["email"]}))["_id"]
    order = await seeded_order(customer, "delivered")
    await db.orders.update_one({"_id": order}, {"$set": {
        "food_review": {"stars": 4, "text": "Demo food review", "hidden": False, "created_at": utcnow()},
        "partner_review": {"stars": 3, "text": "Demo rider review", "hidden": False, "created_at": utcnow()},
    }})
    result = await client.get(url, params={"kind": "partner", "visibility": "visible", "q": "rider"})
    assert result.status_code == 200, result.text
    data = result.json()["data"]
    assert data["total"] == 1 and data["rows"][0]["order_id"] == str(order)
    legacy = f"/admin/orders/{order}/reviews/partner/hide"
    assert (await client.post(legacy, json={"reason": "Moderated demo text"})).status_code == 200
    assert (await client.post(legacy, json={"reason": "Repeated"})).status_code == 409
    data = (await client.get(url, params={"visibility": "hidden"})).json()["data"]
    assert data["total"] == 1 and data["rows"][0]["hide_reason"] == "Moderated demo text"
    assert (await client.post(f"/admin/media/reviews/{order}/partner/restore", json={"reason": "Review restored"})).status_code == 200
    detail = (await client.get(f"{url}/{order}/partner")).json()["data"]
    assert detail["review"]["text"] == "Demo rider review" and detail["review"]["hidden"] is False
    assert len(detail["history"]) == 2
    assert await db.notifications.count_documents({"user_id": customer, "title": "Review hidden"}) == 1
    assert await db.notifications.count_documents({"user_id": customer, "title": "Review restored"}) == 1

"""Admin application review and partner reporting on the isolated database."""
import pytest
from bson import ObjectId
from gridfs import AsyncGridFSBucket

from app.db.mongo import get_db
from app.routers import new_doc
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import assignment_partner, customer_and_admin, seeded_order

pytestmark = pytest.mark.anyio
# Fictional bytes used only to exercise the protected PDF preview. No real ID.
PDF = b"%PDF-1.4\nBitezy test verification document\n%%EOF"


async def private_document(owner, *, logical_owner=None):
    db = get_db()
    meta = {"kind": "partner_document", "owner_id": owner, "private": True}
    grid_id = await AsyncGridFSBucket(db).upload_from_stream("demo.pdf", PDF, metadata={
        **meta, "contentType": "application/pdf",
    })
    file_id = ObjectId()
    await db.files.insert_one(new_doc(
        _id=file_id, filename="demo.pdf", contentType="application/pdf", length=len(PDF),
        metadata={**meta, "owner_id": logical_owner or owner}, gridfs_id=grid_id,
    ))
    return file_id


async def pending_partner():
    db = get_db()
    partner, creds = await assignment_partner("applicant@example.com", "Demo Applicant")
    await db.users.update_one({"_id": partner}, {"$set": {
        "status": "pending", "partner.online": False, "phone": "+919800000099",
        "partner.date_of_birth": "2000-01-01", "partner.vehicle_available": True,
    }})
    return partner, creds


async def review(client, partner):
    response = await client.get(f"/admin/portal/partners/{partner}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_approval_requires_current_owned_documents_and_admin_review(client):
    await customer_and_admin(client)
    db = get_db()
    partner, _ = await pending_partner()
    document_id = await private_document(partner)
    await db.users.update_one({"_id": partner}, {"$set": {"partner.documents_file_ids": [document_id]}})
    url = f"/admin/ops/accounts/{partner}/approve"
    detail = await review(client, partner)
    assert detail["profile"]["vehicle_available"] is True
    assert detail["documents"][0]["valid"] is True and detail["documents"][0]["viewed"] is False
    assert detail["can_approve"] is False
    assert (await client.post(url, json={"reason": "Reviewed"})).status_code == 409

    response = await client.get(f"/admin/media/files/{document_id}")
    assert response.status_code == 200 and response.content == PDF
    detail = await review(client, partner)
    assert detail["can_approve"] is True and detail["documents"][0]["viewed"] is True
    before = await db.users.find_one({"_id": partner})
    response = await client.post(url, json={"reason": "Reviewed fictional verification document and vehicle details"})
    assert response.status_code == 200, response.text
    after = await db.users.find_one({"_id": partner})
    assert after["status"] == "active" and after["token_version"] == before["token_version"] + 1
    assert after["partner"]["online"] is False
    entry = await db.audit_logs.find_one({"target.id": partner, "action": "users.approve"})
    assert entry["after"]["reviewed_document_ids"] == [document_id]
    assert (await client.post(url, json={"reason": "Duplicate approval"})).status_code == 409


async def test_missing_vehicle_and_invalid_document_metadata_block_approval(client):
    await customer_and_admin(client)
    db = get_db()
    partner, _ = await pending_partner()
    other, _ = await assignment_partner("other@example.com", "Other Rider")
    wrong = await private_document(other, logical_owner=partner)
    await db.users.update_one({"_id": partner}, {"$set": {"partner.documents_file_ids": [wrong]}})
    detail = await review(client, partner)
    assert not detail["documents"][0]["valid"]
    assert not detail["can_approve"]
    url = f"/admin/ops/accounts/{partner}/approve"
    assert (await client.post(url, json={"reason": "Should fail"})).status_code == 409

    correct = await private_document(partner)
    await db.users.update_one({"_id": partner}, {
        "$set": {"partner.documents_file_ids": [correct]}, "$unset": {"partner.vehicle": ""},
    })
    assert (await client.get(f"/admin/media/files/{correct}")).status_code == 200
    detail = await review(client, partner)
    assert detail["documents"][0]["valid"] and detail["documents"][0]["viewed"]
    assert not detail["can_approve"]
    assert any("registration" in reason for reason in detail["approval_issues"])
    assert (await client.post(url, json={"reason": "Still missing vehicle details"})).status_code == 409


async def test_reopen_rejected_application_and_review_corrected_documents(client):
    await customer_and_admin(client)
    db = get_db()
    partner, _ = await pending_partner()
    previous = await private_document(partner)
    await db.users.update_one({"_id": partner}, {"$set": {"partner.documents_file_ids": [previous]}})
    base = f"/admin/ops/accounts/{partner}"
    assert (await client.post(base+"/reopen", json={"reason": "Not rejected yet"})).status_code == 409
    assert (await client.post(base+"/reject", json={"reason": "Document unreadable"})).status_code == 200
    rejected = await db.users.find_one({"_id": partner})
    assert rejected["status"] == "rejected" and rejected["partner"]["rejection_reason"] == "Document unreadable"
    response = await client.post(base+"/reopen", json={"reason": "Upload a legible replacement document"})
    assert response.status_code == 200, response.text
    reopened = await db.users.find_one({"_id": partner})
    assert reopened["status"] == "pending" and reopened["partner"]["documents_file_ids"] == []
    assert reopened["token_version"] == rejected["token_version"] + 1
    assert reopened["partner"]["rejection_reason"] == "Upload a legible replacement document"
    assert await db.files.find_one({"_id": previous})  # Retain old evidence.
    audit = await db.audit_logs.find_one({"target.id": partner, "action": "users.reopen"})
    assert audit["before"]["document_ids"] == [previous]
    assert audit["after"]["document_ids"] == []
    assert (await client.post(base+"/reopen", json={"reason": "Duplicate reopen"})).status_code == 409
    assert not (await review(client, partner))["can_approve"]

    # Simulate the existing partner-application module linking corrected bytes;
    # applicant-side API integration is tested separately on the partner branch.
    corrected = await private_document(partner)
    await db.users.update_one({"_id": partner}, {"$set": {"partner.documents_file_ids": [corrected]}})
    assert (await client.post(base+"/approve", json={"reason": "Not yet viewed"})).status_code == 409
    assert (await client.get(f"/admin/media/files/{corrected}")).status_code == 200
    assert (await client.post(base+"/approve", json={"reason": "Reviewed corrected application"})).status_code == 200
    final = await db.users.find_one({"_id": partner})
    assert final["status"] == "active"
    assert "rejection_reason" not in final["partner"]
    assert final["partner"]["documents_file_ids"] == [corrected]


async def test_partner_summary_reports_real_activity_and_is_admin_only(client):
    db = get_db()
    partner, creds = await assignment_partner("stats@example.com", "Stats Rider")
    url = f"/admin/portal/partners/{partner}"
    assert (await client.get(url)).status_code == 401
    customer = await customer_and_admin(client)
    other, _ = await assignment_partner("another@example.com", "Other Rider")
    for status, stars, hidden in [
        ("ready", None, False), ("picked_up", None, False),
        ("delivered", 4, False), ("delivered", 1, True), ("cancelled", None, False),
    ]:
        order = await seeded_order(customer, status)
        values = {"partner_id": partner}
        if stars is not None:
            values["partner_review"] = {"stars": stars, "hidden": hidden}
        await db.orders.update_one({"_id": order}, {"$set": values})
        if status == "delivered":
            await db.partner_earnings.insert_one(new_doc(
                order_id=order, partner_id=partner, base_paise=1000, distance_paise=500, total_paise=1500,
            ))
    unrelated = await seeded_order(customer, "delivered")
    await db.orders.update_one({"_id": unrelated}, {"$set": {"partner_id": other}})
    await db.users.update_one({"_id": partner}, {"$set": {"partner.cash_in_hand_paise": 2500}})
    for status in ("pending", "mismatch"):
        await db.cash_ledger.insert_one(new_doc(
            partner_id=partner, type="deposit", status=status, amount_paise=1000, balance_after_paise=2500,
        ))
    detail = await review(client, partner)
    assert detail["active_count"] == 2
    assert {r["status"] for r in detail["active_deliveries"]} == {"ready", "picked_up"}
    assert detail["performance"] == {
        "delivered": 2, "cancelled_while_assigned": 1, "rating_average": 4.0, "rating_count": 1,
        "recorded_earnings_paise": 3000, "earning_records": 2, "cash_in_hand_paise": 2500,
        "pending_deposits": 1, "mismatched_deposits": 1,
    }
    assert "password_hash" not in detail["account"]
    assert (await client.post("/auth/login", json=creds)).status_code == 200
    assert (await client.get(url)).status_code == 403
    assert (await client.post("/auth/login", json={"email": "riya@example.com", "password": "riya-password-123"})).status_code == 200
    assert (await client.get(url)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    assert (await client.get("/admin/portal/partners/000000000000000000000001")).status_code == 404

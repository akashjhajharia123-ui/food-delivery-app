"""Integration tests for simulated cash and wallet reconciliation."""
import asyncio
from uuid import uuid4

import pytest
from bson import ObjectId

from app.db.mongo import get_db
from app.routers import new_doc
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import assignment_partner, customer_and_admin, seeded_order, complaint_for

pytestmark = pytest.mark.anyio


async def cash_partner(email="cash-rider@example.com", amount=10000):
    partner, credentials = await assignment_partner(email, "Cash Rider")
    db = get_db()
    await db.cash_ledger.insert_one(new_doc(
        partner_id=partner, type="collect", amount_paise=amount,
        order_id=ObjectId(), balance_after_paise=amount,
    ))
    await db.users.update_one({"_id": partner}, {"$set": {"partner.cash_in_hand_paise": amount}})
    return partner, credentials


async def deposit(client, partner, credentials, amount=3000, reference="DEMO-123"):
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    response = await client.post("/partner/cash/deposit", json={"amount_paise": amount, "reference": reference})
    assert response.status_code == 200, response.text
    entry = await get_db().cash_ledger.find_one(
        {"partner_id": partner, "type": "deposit", "deposit_ref": reference})
    assert entry
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    return entry


async def stored_cash(partner):
    return (await get_db().users.find_one({"_id": partner}))["partner"]["cash_in_hand_paise"]


async def test_finance_summary_records_and_permissions(client):
    path = "/admin/portal/finance"
    assert (await client.get(path+"/overview")).status_code == 401
    await sign_up_customer(client)
    assert (await client.get(path+"/overview")).status_code == 403
    assert (await client.get(path+"/records")).status_code == 403
    db = get_db()
    partner, credentials = await cash_partner()
    entry = await deposit(client, partner, credentials)
    response = await client.get(path+"/overview")
    assert response.status_code == 200, response.text
    overview = response.json()["data"]
    assert overview["cash"]["collected_paise"] == 10000
    assert overview["cash"]["submitted_paise"] == overview["cash"]["pending_paise"] == 3000
    assert overview["cash"]["recorded_cash_paise"] == overview["cash"]["expected_cash_paise"] == 7000
    assert overview["cash"]["difference_paise"] == 0
    response = await client.get(path+"/records", params={"kind": "deposits", "status": "pending"})
    assert response.status_code == 200, response.text
    page = response.json()["data"]
    assert page["total"] == 1 and page["rows"][0]["_id"] == str(entry["_id"])
    assert (await client.get(path+"/records", params={"page": 0})).status_code == 422
    response = await client.get(path+"/records", params={"kind": "partners"})
    assert response.status_code == 200, response.text
    rows = response.json()["data"]["rows"]
    row = next(r for r in rows if r["_id"] == str(partner))
    assert row["cash"]["difference_paise"] == 0
    assert "password_hash" not in row
    assert (await client.get(path+"/deposits/"+str(entry["_id"]))).status_code == 200
    assert await db.cash_ledger.count_documents({"partner_id": partner}) == 2


async def test_deposit_submission_atomic_retry_and_validation(client):
    partner, credentials = await cash_partner()
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    path = "/partner/cash/deposit"
    body = {"amount_paise": 3000, "reference": "RETRY-123"}
    results = await asyncio.gather(client.post(path, json=body), client.post(path, json=body))
    assert any(r.status_code == 200 for r in results), [r.text for r in results]
    assert all(r.status_code in (200, 409) for r in results), [r.text for r in results]
    assert (await client.post(path, json={**body, "reference": " retry-123 "})).status_code == 200
    assert (await client.post(path, json={**body, "amount_paise": 4000})).status_code == 409
    assert (await client.post(path, json={"amount_paise": 9000, "reference": "TOO-MUCH"})).status_code == 422
    assert (await client.post(path, json={"amount_paise": 1.5, "reference": "FRACTION"})).status_code == 422
    assert await stored_cash(partner) == 7000
    assert await get_db().cash_ledger.count_documents({"partner_id": partner, "type": "deposit"}) == 1


async def test_confirmation_requires_exact_verified_amount_and_never_debits_again(client):
    partner, credentials = await cash_partner()
    entry = await deposit(client, partner, credentials)
    target = entry["_id"]
    db = get_db()
    path = f"/admin/cash/{target}/confirm"
    body = {"verified_amount_paise": 3000, "expected_reference": "DEMO-123", "reason": "Compared demo receipt"}
    assert (await client.post(path, json={})).status_code == 422
    assert (await client.post(path, json={**body, "verified_amount_paise": 2999})).status_code == 409
    assert (await client.post(path, json={**body, "expected_reference": "OLD"})).status_code == 409
    # A partner cannot approve their own submitted deposit.
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    assert (await client.post(path, json=body)).status_code == 403
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    replies = await asyncio.gather(client.post(path, json=body), client.post(path, json=body))
    assert sorted(r.status_code for r in replies) == [200, 409], [r.text for r in replies]
    assert await stored_cash(partner) == 7000
    final = await db.cash_ledger.find_one({"_id": target})
    assert final["status"] == "confirmed" and final["amount_paise"] == 3000
    assert await db.cash_ledger.count_documents({"partner_id": partner, "type": "deposit"}) == 1
    assert await db.audit_logs.count_documents({"action": "cash.deposit.confirm", "target.id": target}) == 1
    assert await db.notifications.count_documents({"user_id": partner, "title": "Cash deposit confirmed"}) == 1


async def test_mismatch_reference_correction_and_original_retry(client):
    db = get_db()
    partner, credentials = await cash_partner()
    other, other_credentials = await cash_partner("other-cash@example.com")
    entry = await deposit(client, partner, credentials, reference="SHARED-REF")
    await deposit(client, other, other_credentials, reference="SHARED-REF")
    target = entry["_id"]
    base = f"/admin/cash/{target}"
    body = {"verified_amount_paise": 3000, "expected_reference": "SHARED-REF", "reason": "Reviewed"}
    response = await client.get(f"/admin/portal/finance/deposits/{target}")
    assert response.status_code == 200
    assert response.json()["data"]["duplicate_reference"] is True
    assert (await client.post(base+"/confirm", json=body)).status_code == 409
    assert (await client.post(base+"/mismatch", json={"reason": "Reference discrepancy"})).status_code == 200
    assert await db.notifications.find_one({"user_id": partner, "title": "Cash deposit needs correction"})
    assert await db.notifications.find_one({"cash_entry_id": target, "alert_status": "open"})
    correction = {"expected_reference": "SHARED-REF", "reference": "CORRECTED-REF", "reason": "Checked original receipt"}
    assert (await client.post(base+"/correct", json={**correction, "reference": "SHARED-REF"})).status_code == 409
    assert (await client.post(base+"/correct", json={**correction, "amount_paise": 1000})).status_code == 422
    response = await client.post(base+"/correct", json=correction)
    assert response.status_code == 200, response.text
    current = await db.cash_ledger.find_one({"_id": target})
    assert current["status"] == "pending" and current["amount_paise"] == 3000
    assert current["deposit_ref"] == "CORRECTED-REF"
    assert await db.notifications.find_one({"cash_entry_id": target, "alert_status": "handled"})
    event = await db.audit_logs.find_one({"target.id": target, "action": "cash.deposit.correct"})
    assert event["before"]["deposit_ref"] == "SHARED-REF" and event["after"]["deposit_ref"] == "CORRECTED-REF"
    assert (await client.post("/auth/login", json=credentials)).status_code == 200
    assert (await client.post("/partner/cash/deposit", json={"amount_paise": 3000, "reference": "SHARED-REF"})).status_code == 200
    assert await stored_cash(partner) == 7000
    assert await db.cash_ledger.count_documents({"partner_id": partner, "type": "deposit"}) == 1
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    assert (await client.post(base+"/confirm", json={**body, "expected_reference": "CORRECTED-REF"})).status_code == 200
    assert await stored_cash(partner) == 7000


async def test_confirmation_refuses_unreconciled_partner_cash(client):
    partner, credentials = await cash_partner()
    entry = await deposit(client, partner, credentials)
    db = get_db()
    await db.users.update_one({"_id": partner}, {"$inc": {"partner.cash_in_hand_paise": 500}})
    target = entry["_id"]
    response = await client.get(f"/admin/portal/finance/deposits/{target}")
    assert response.status_code == 200
    assert response.json()["data"]["cash"]["difference_paise"] == 500
    assert (await client.post(f"/admin/cash/{target}/confirm", json={
        "verified_amount_paise": 3000, "expected_reference": "DEMO-123", "reason": "Review",
    })).status_code == 409
    assert (await db.cash_ledger.find_one({"_id": target}))["status"] == "pending"
    assert await stored_cash(partner) == 7500


async def test_wallet_and_order_refund_reconciliation(client):
    customer = await customer_and_admin(client)
    db = get_db()
    partner, _ = await assignment_partner("earning-rider@example.com", "Earning Rider")
    result = await client.post("/admin/ops/wallet-adjust", json={
        "user_id": str(customer), "amount_paise": 20000, "reason": "Demo balance", "idempotency_key": str(uuid4()),
    })
    assert result.status_code == 200, result.text
    order = await seeded_order(customer, "delivered")  # fixture ledger debit
    await db.users.update_one({"_id": customer}, {"$inc": {"wallet_balance_paise": -10000}})
    await db.orders.update_one({"_id": order}, {"$set": {"partner_id": partner}})
    await db.partner_earnings.insert_one(new_doc(
        partner_id=partner, order_id=order, base_paise=3000, distance_paise=500, tip_paise=1000, total_paise=4500,
    ))
    complaint = await complaint_for(customer, order)
    result = await client.post(f"/admin/ops/refunds/{complaint}", json={"amount_paise": 4000, "reason": "Partial refund"})
    assert result.status_code == 200, result.text
    url = f"/admin/portal/finance/orders/{order}"
    result = await client.get(url)
    assert result.status_code == 200, result.text
    detail = result.json()["data"]
    assert detail["reconciled"] is True and detail["wallet_refunded_paise"] == 4000
    assert detail["remaining_refundable_paise"] == 5000 # bill 9000, tip excluded
    response = await client.get(f"/admin/portal/finance/wallets/{customer}")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["difference_paise"] == 0
    await db.orders.update_one({"_id": order}, {"$set": {"refund_paise": 5000}})
    detail = (await client.get(url)).json()["data"]
    assert detail["reconciled"] is False and any("Recorded refund" in i for i in detail["issues"])
    assert (await db.orders.find_one({"_id": order}))["refund_paise"] == 5000


async def test_delivered_cod_collection_and_earnings_checks(client):
    customer = await customer_and_admin(client)
    db = get_db()
    partner, _ = await assignment_partner("cod-rider@example.com", "COD Rider")
    order = await seeded_order(customer, "delivered")
    await db.wallet_transactions.delete_many({"order_id": order})
    await db.orders.update_one({"_id": order}, {"$set": {
        "partner_id": partner, "payment": {"method": "cod", "wallet_used_paise": 0,
                                          "to_collect_paise": 10000, "status": "paid"},
    }})
    path = f"/admin/portal/finance/orders/{order}"
    response = await client.get(path)
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert any("collection evidence" in i for i in detail["issues"])
    assert any("no recorded partner earning" in i for i in detail["issues"])
    await db.cash_ledger.insert_one(new_doc(
        partner_id=partner, order_id=order, type="collect", amount_paise=10000, balance_after_paise=10000,
    ))
    await db.partner_earnings.insert_one(new_doc(
        partner_id=partner, order_id=order, base_paise=3000, distance_paise=500, tip_paise=1000, total_paise=4500,
    ))
    detail = (await client.get(path)).json()["data"]
    assert detail["reconciled"] is True and detail["cash_collected_paise"] == 10000
    assert detail["remaining_refundable_paise"] == 9000

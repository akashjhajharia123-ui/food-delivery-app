"""Admin demo-finance verification. Keep ledger amounts and legacy cash timing."""
import asyncio
import hashlib
import re
from typing import Literal

from bson import ObjectId
from fastapi import Depends, HTTPException, Query
from pydantic import Field
from pymongo import ReturnDocument

from app.admin_operations import ReasonInput, atomic, audit, notice, valid_reason
from app.core.deps import require_role
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import new_doc, oid, utcnow

PAGE_SIZE = 25
DEPOSIT_STATES = ("pending", "mismatch", "confirmed")


class DepositConfirmation(ReasonInput):
    verified_amount_paise: int = Field(strict=True, gt=0, le=2**63-1)
    expected_reference: str = Field(max_length=100)


class DepositCorrection(ReasonInput):
    expected_reference: str = Field(max_length=100)
    reference: str = Field(min_length=1, max_length=100)


def ref_match(reference):
    return {"$regex": r"^\s*" + re.escape(reference.strip()) + r"\s*$", "$options": "i"}


def normalize_ref(reference):
    value = reference.strip()
    if not value or len(value) > 100 or any(ord(c) < 32 for c in value):
        raise HTTPException(422, "Enter a valid deposit reference (1–100 characters).")
    return value


async def grouped(db_collection, match, key, session=None):
    cursor = await db_collection.aggregate([
        {"$match": match},
        {"$group": {"_id": key, "count": {"$sum": 1}, "amount_paise": {"$sum": "$amount_paise"}}},
    ], session=session)
    return {row["_id"]: {"count": row["count"], "amount_paise": row["amount_paise"]}
            for row in await cursor.to_list(None)}


def cash_totals(rows, recorded):
    def amount(key):
        return rows.get(key, {}).get("amount_paise", 0)
    # Every submission already reduced stored cash under the current partner
    # implementation, regardless of its later verification status.
    collected = amount("collect")
    deposits = sum(v["amount_paise"] for k, v in rows.items() if k != "collect")
    expected = collected - deposits
    return {
        "recorded_cash_paise": recorded, "collected_paise": collected,
        "submitted_paise": deposits, "confirmed_paise": amount("confirmed"),
        "pending_paise": amount("pending"), "mismatch_paise": amount("mismatch"),
        "unknown_deposit_paise": deposits - amount("confirmed") - amount("pending") - amount("mismatch"),
        "confirmed_count": rows.get("confirmed", {}).get("count", 0),
        "pending_count": rows.get("pending", {}).get("count", 0),
        "mismatch_count": rows.get("mismatch", {}).get("count", 0),
        "expected_cash_paise": expected, "difference_paise": recorded - expected,
    }


async def cash_position(db, partner, session=None):
    rows = await grouped(db.cash_ledger, {"partner_id": partner["_id"]},
                         {"$cond": [{"$eq": ["$type", "collect"]}, "collect",
                                    {"$ifNull": ["$status", "unknown"]}]}, session)
    return cash_totals(rows, (partner.get("partner") or {}).get("cash_in_hand_paise", 0))


async def partner_for(db, partner_id, session=None):
    partner = await db.users.find_one({"_id": partner_id, "role": "partner",
                                      "deleted_at": {"$exists": False}},
                                     {"name": 1, "email": 1, "status": 1,
                                      "partner.cash_in_hand_paise": 1}, session=session)
    if not partner:
        raise HTTPException(409, "Deposit partner is unavailable.")
    return partner


async def get_deposit(db, target, session=None):
    entry = await db.cash_ledger.find_one({"_id": target, "type": "deposit"}, session=session)
    if not entry:
        raise HTTPException(404, "Deposit not found.")
    return entry


async def duplicate_reference(db, entry_id, reference, session=None):
    if not reference.strip():
        return False
    return bool(await db.cash_ledger.find_one(
        {"_id": {"$ne": entry_id}, "type": "deposit", "deposit_ref": ref_match(reference)},
        {"_id": 1}, session=session,
    ))


async def deposit_decision(entry_id, action, payload, actor):
    db, target, reason = get_db(), oid(entry_id), valid_reason(payload.reason)
    async def work(session):
        entry = await get_deposit(db, target, session)
        partner = await partner_for(db, entry["partner_id"], session)
        old = entry.get("status")
        reference = entry.get("deposit_ref") or ""
        amount = entry.get("amount_paise", 0)
        before = {"status": old, "deposit_ref": reference, "amount_paise": amount,
                  "partner_id": partner["_id"], "mismatch_reason": entry.get("mismatch_reason")}
        if action == "confirm":
            if old != "pending":
                raise HTTPException(409, "Only a pending deposit can be confirmed.")
            if payload.expected_reference != reference or payload.verified_amount_paise != amount:
                raise HTTPException(409, "Verified amount or reviewed reference does not match. Flag the discrepancy.")
            normalized = normalize_ref(reference)
            if await duplicate_reference(db, target, normalized, session):
                raise HTTPException(409, "Duplicate deposit reference. Resolve the discrepancy first.")
            position = await cash_position(db, partner, session)
            if position["difference_paise"] or position["expected_cash_paise"] < 0 or position["unknown_deposit_paise"]:
                raise HTTPException(409, "Partner ledger and stored cash do not reconcile. Investigate before confirming.")
            status = "confirmed"
            changes = {"status": status, "confirmed_by": actor["_id"], "mismatch": False}
            # Reserve a verification reference atomically using the existing
            # audit collection's unique _id. This also guards concurrent
            # confirmations if two references are corrected concurrently.
            audit_id = ObjectId(hashlib.sha256(
                ("bitezy:cash-confirm:" + normalized.casefold()).encode()
            ).digest()[:12])
        elif action == "mismatch":
            if old != "pending":
                raise HTTPException(409, "Only a pending deposit can be flagged.")
            status = "mismatch"
            changes = {"status": status, "mismatch_reason": reason, "mismatch": True}
        elif action == "correct":
            if old != "mismatch":
                raise HTTPException(409, "Flag the deposit before recording corrections.")
            if payload.expected_reference != reference:
                raise HTTPException(409, "Deposit reference changed. Refresh and review again.")
            corrected = normalize_ref(payload.reference)
            if await duplicate_reference(db, target, corrected, session):
                raise HTTPException(409, "Corrected reference already belongs to another deposit.")
            status = "pending"
            changes = {"status": status, "deposit_ref": corrected, "mismatch": False, "confirmed_by": None}
        else:
            raise HTTPException(404, "Unknown deposit action.")
        changes["updated_at"] = utcnow()
        update = {"$set": changes}
        if action in ("confirm", "correct"):
            update["$unset"] = {"mismatch_reason": ""}
        result = await db.cash_ledger.update_one(
            {"_id": target, "type": "deposit", "status": old}, update, session=session)
        if not result.modified_count:
            raise HTTPException(409, "Deposit changed concurrently.")
        after = {**before, "status": status, "deposit_ref": changes.get("deposit_ref", reference),
                 "mismatch_reason": changes.get("mismatch_reason")}
        if action == "confirm":
            await db.audit_logs.insert_one(new_doc(
                _id=audit_id, actor_id=actor["_id"], actor_role="admin", action="cash.deposit.confirm",
                target={"type": "cash_ledger", "id": target}, before=before, after=after, reason=reason,
            ), session=session)
        else:
            await audit(db, session, actor, "cash.deposit."+action, "cash_ledger", target, before, after, reason)
        if action == "mismatch":
            await db.notifications.insert_one(new_doc(
                user_id=actor["_id"], cash_entry_id=target, type="cash_mismatch",
                title="Deposit needs correction", body=reason, read=False, alert_status="open",
            ), session=session)
            title = "Cash deposit needs correction"
        else:
            await db.notifications.update_many(
                {"cash_entry_id": target, "type": "cash_mismatch", "alert_status": "open"},
                {"$set": {"alert_status": "handled", "read": True, "updated_at": utcnow()}}, session=session,
            )
            title = "Cash deposit confirmed" if action == "confirm" else "Cash deposit returned for verification"
        await notice(db, session, partner["_id"], title, reason)
        # Crucially, no balance update, second debit, or new cash movement.
        return {"status": status}
    return await atomic(work)


async def submit_legacy_deposit(payload, actor):
    """Preserve the existing submission/debit contract, but make it atomic.

    Nonblank references are retry identifiers per partner. Blank legacy
    references are still accepted by the shared API until the team approves
    stricter input rules; admins cannot confirm them without correction.
    """
    raw = payload.get("amount_paise", 0)
    if isinstance(raw, bool) or not (isinstance(raw, int) or
                                     isinstance(raw, str) and re.fullmatch(r"[0-9]{1,19}", raw)):
        raise HTTPException(422, "Deposit amount must be an integer number of paise.")
    amount = int(raw)
    if not 0 < amount <= 2**63-1:
        raise HTTPException(422, "Deposit amount must be positive.")
    reference = str(payload.get("reference") or "")[:100].strip()
    db, target = get_db(), actor["_id"]
    async def work(session):
        if reference:
            existing = await db.cash_ledger.find_one(
                {"partner_id": target, "type": "deposit", "deposit_ref": ref_match(reference)},
                session=session,
            )
            if not existing:
                # A correction preserves the original identifier in audit
                # history, so an old client retry cannot debit again.
                previous = await db.audit_logs.find_one({
                    "action": "cash.deposit.correct", "before.partner_id": target,
                    "before.deposit_ref": ref_match(reference),
                }, session=session)
                if previous:
                    existing = await db.cash_ledger.find_one(
                        {"_id": previous["target"]["id"], "partner_id": target, "type": "deposit"},
                        session=session,
                    )
            if existing:
                if existing["amount_paise"] != amount:
                    raise HTTPException(409, "Deposit reference was already used for a different amount.")
                return {"status": "pending_confirmation"}
        updated = await db.users.find_one_and_update(
            {"_id": target, "role": "partner", "status": "active", "deleted_at": {"$exists": False},
             "partner.cash_in_hand_paise": {"$gte": amount}},
            {"$inc": {"partner.cash_in_hand_paise": -amount}, "$set": {"updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER, session=session,
        )
        if not updated:
            raise HTTPException(422, "Deposit must be within the cash balance.")
        await db.cash_ledger.insert_one(new_doc(
            partner_id=target, type="deposit", amount_paise=amount, deposit_ref=reference,
            confirmed_by=None, mismatch=False, balance_after_paise=updated["partner"]["cash_in_hand_paise"],
            status="pending",
        ), session=session)
        return {"status": "pending_confirmation"}
    return await atomic(work)


async def wallet_position(db, target):
    account = await db.users.find_one({"_id": target, "role": "customer", "deleted_at": {"$exists": False}},
                                      {"name": 1, "wallet_balance_paise": 1, "status": 1})
    if not account:
        raise HTTPException(404, "Customer not found.")
    rows = await grouped(db.wallet_transactions, {"user_id": target}, "$type")
    credited = rows.get("credit", {}).get("amount_paise", 0)
    debited = rows.get("debit", {}).get("amount_paise", 0)
    recorded = account.get("wallet_balance_paise", 0)
    return {"account": account, "credits_paise": credited, "debits_paise": debited,
            "expected_paise": credited - debited, "recorded_paise": recorded,
            "difference_paise": recorded - (credited - debited)}


async def earning_totals(db, match):
    cursor = await db.partner_earnings.aggregate([
        {"$match": match},
        {"$group": {"_id": None, "count": {"$sum": 1}, "total_paise": {"$sum": "$total_paise"},
                    "base_paise": {"$sum": "$base_paise"}, "distance_paise": {"$sum": "$distance_paise"},
                    "tip_paise": {"$sum": {"$ifNull": ["$tip_paise", 0]}}}},
    ])
    rows = await cursor.to_list(1)
    return {k: v for k, v in rows[0].items() if k != "_id"} if rows else dict.fromkeys(
        ("count", "total_paise", "base_paise", "distance_paise", "tip_paise"), 0)


async def order_finance(db, target):
    order = await db.orders.find_one({"_id": target}, {
        "order_no": 1, "customer_id": 1, "partner_id": 1, "status": 1, "payment": 1,
        "bill.total_paise": 1, "tip_paise": 1, "refund_paise": 1, "quoted_earnings_paise": 1,
    })
    if not order:
        raise HTTPException(404, "Order not found.")
    paid, refunds, collection, earning = await asyncio.gather(
        grouped(db.wallet_transactions, {"order_id": target, "user_id": order["customer_id"],
                                         "type": "debit", "reason": "order_payment"}, "$type"),
        grouped(db.wallet_transactions, {"order_id": target, "user_id": order["customer_id"],
                                         "type": "credit", "reason": "refund"}, "$type"),
        db.cash_ledger.find_one({"order_id": target, "type": "collect"},
                                {"amount_paise": 1, "partner_id": 1}),
        db.partner_earnings.find_one({"order_id": target},
                                    {"partner_id": 1, "base_paise": 1, "distance_paise": 1,
                                     "tip_paise": 1, "total_paise": 1}),
    )
    debit = paid.get("debit", {}).get("amount_paise", 0)
    credit = refunds.get("credit", {}).get("amount_paise", 0)
    cash = collection.get("amount_paise", 0) if collection else 0
    bill = order["bill"]["total_paise"]
    tip = order.get("tip_paise", 0)
    method, status = order["payment"]["method"], order["status"]
    expected_wallet = order["payment"].get("wallet_used_paise", 0)
    expected_cash = order["payment"].get("to_collect_paise", 0)
    issues = []
    if method == "wallet":
        if expected_wallet <= 0 or debit != expected_wallet or expected_wallet != bill + tip:
            issues.append("Wallet charge does not match submitted order payment.")
        if collection:
            issues.append("Unexpected cash collection for a wallet order.")
    elif method == "cod":
        if expected_cash != bill + tip:
            issues.append("Expected cash does not match the order bill plus tip.")
        if debit:
            issues.append("Unexpected wallet charge for a cash order.")
        if status == "delivered" and (not collection or cash != expected_cash or
                                      collection["partner_id"] != order.get("partner_id")):
            issues.append("Delivered cash order has missing or mismatched collection evidence.")
        if status != "delivered" and collection:
            issues.append("Cash collection exists before delivery or after cancellation.")
    else:
        issues.append("Unsupported payment method.")
    if order.get("refund_paise", 0) != credit:
        issues.append("Recorded refund does not match credited wallet refunds.")
    cap = min(debit if method == "wallet" else cash, bill)
    if status == "cancelled":
        if method == "wallet" and credit != debit:
            issues.append("Cancelled prepaid order has not received its complete refund.")
        if method == "cod" and credit:
            issues.append("Cancelled cash order has an unexpected refund.")
        available = 0
    elif status == "delivered":
        if credit > cap:
            issues.append("Refunds exceed verified eligible payment (tips excluded).")
        available = max(0, cap-credit)
    else:
        if credit:
            issues.append("Refund exists on a non-terminal order.")
        available = 0
    if status == "delivered":
        if not earning:
            issues.append("Delivered order has no recorded partner earning.")
        elif (earning["partner_id"] != order.get("partner_id") or earning.get("tip_paise", 0) != tip
              or earning["total_paise"] != earning["base_paise"] + earning["distance_paise"] + earning.get("tip_paise", 0)):
            issues.append("Partner earning assignment or component total does not reconcile.")
    elif earning:
        issues.append("Partner earning exists for a non-delivered order.")
    return {"order": order, "wallet_charged_paise": debit, "wallet_refunded_paise": credit,
            "cash_collected_paise": cash, "remaining_refundable_paise": available,
            "earning": earning, "issues": issues,
            "refund_requires_review": bool(issues), "reconciled": not issues}


def register_finance_routes(portal):
    @portal.get("/finance/overview")
    async def finance_overview():
        db = get_db()
        partners, ledger, wallets, earnings, config = await asyncio.gather(
            db.users.aggregate([{"$match": {"role": "partner", "deleted_at": {"$exists": False}}},
                                {"$group": {"_id": None, "count": {"$sum": 1},
                                            "cash": {"$sum": {"$ifNull": ["$partner.cash_in_hand_paise", 0]}}}}]),
            grouped(db.cash_ledger, {}, {"$cond": [{"$eq": ["$type", "collect"]}, "collect",
                                                  {"$ifNull": ["$status", "unknown"]}]}),
            grouped(db.wallet_transactions, {}, "$type"),
            earning_totals(db, {}),
            db.settings.find_one({"_id": "platform"}, {"partner_cash_limit_paise": 1}),
        )
        rows = await partners.to_list(1)
        partner = rows[0] if rows else {"count": 0, "cash": 0}
        return document({"cash": cash_totals(ledger, partner["cash"]), "partner_count": partner["count"],
                         "wallet": wallets, "earnings": earnings,
                         "cash_limit_paise": (config or {}).get("partner_cash_limit_paise")})

    @portal.get("/finance/records")
    async def finance_records(kind: Literal["deposits", "wallets", "earnings", "partners"] = "deposits",
                              status: Literal["all", "pending", "mismatch", "confirmed"] = "all",
                              page: int = Query(default=1, ge=1, le=100000)):
        db = get_db()
        if kind == "partners":
            collection, query, projection = db.users, {"role": "partner", "deleted_at": {"$exists": False}}, {
                "name": 1, "email": 1, "status": 1, "partner.cash_in_hand_paise": 1}
        elif kind == "deposits":
            collection, query, projection = db.cash_ledger, {"type": "deposit"}, None
            if status != "all":
                query["status"] = status
        elif kind == "wallets":
            collection, query, projection = db.wallet_transactions, {}, {
                "user_id": 1, "type": 1, "amount_paise": 1, "reason": 1, "balance_after_paise": 1,
                "order_id": 1, "by_admin_id": 1, "note": 1, "created_at": 1}
        else:
            collection, query, projection = db.partner_earnings, {}, None
        count = await collection.count_documents(query)
        rows = await collection.find(query, projection).sort(
            [("created_at", -1), ("_id", -1)]
        ).skip((page-1)*PAGE_SIZE).limit(PAGE_SIZE).to_list(PAGE_SIZE)
        if kind == "partners":
            async def enrich(row):
                row["cash"] = await cash_position(db, row)
                row["earnings"] = await earning_totals(db, {"partner_id": row["_id"]})
            await asyncio.gather(*(enrich(row) for row in rows))
        else:
            field = "user_id" if kind == "wallets" else "partner_id"
            ids = list({row[field] for row in rows})
            people = await db.users.find({"_id": {"$in": ids}}, {"name": 1}).to_list(PAGE_SIZE)
            names = {p["_id"]: p.get("name") for p in people}
            for row in rows:
                row["account_name"] = names.get(row.get(field))
        return document({"rows": rows, "total": count, "page": page, "page_size": PAGE_SIZE})

    @portal.get("/finance/deposits/{entry_id}")
    async def deposit_detail(entry_id: str):
        db, target = get_db(), oid(entry_id)
        entry = await get_deposit(db, target)
        partner = await partner_for(db, entry["partner_id"])
        history = await db.audit_logs.find(
            {"target.type": "cash_ledger", "target.id": target},
            {"action": 1, "reason": 1, "before": 1, "after": 1, "created_at": 1},
        ).sort([("created_at", -1), ("_id", -1)]).limit(20).to_list(20)
        return document({"entry": entry, "partner": partner, "cash": await cash_position(db, partner),
                         "duplicate_reference": await duplicate_reference(db, target, entry.get("deposit_ref") or ""),
                         "history": history})

    @portal.get("/finance/wallets/{customer_id}")
    async def wallet_review(customer_id: str):
        return document(await wallet_position(get_db(), oid(customer_id)))

    @portal.get("/finance/orders/{order_id}")
    async def verify_order(order_id: str):
        return document(await order_finance(get_db(), oid(order_id)))

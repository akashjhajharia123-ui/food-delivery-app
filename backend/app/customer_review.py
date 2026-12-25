"""Read-only customer history and deletion readiness; no data erasure."""
import re
from typing import Literal

from fastapi import Depends, HTTPException, Query

from app.core.deps import require_role
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import oid, utcnow
from app.admin_operations import ReasonInput, atomic, audit, valid_reason

ACCOUNT_FIELDS = {
    "name": 1, "email": 1, "phone": 1, "status": 1, "created_at": 1,
    "wallet_balance_paise": 1, "block_reason": 1, "phone_verified_at": 1,
}
ORDER_FIELDS = {
    "order_no": 1, "status": 1, "created_at": 1, "payment.method": 1,
    "bill.total_paise": 1, "tip_paise": 1, "refund_paise": 1,
}
PAGE_SIZE = 25


async def customer_account(db, target, session=None):
    account = await db.users.find_one(
        {"_id": target, "role": "customer", "deleted_at": {"$exists": False}},
        ACCOUNT_FIELDS, session=session,
    )
    if not account:
        raise HTTPException(404, "Customer not found.")
    return account


async def deletion_checks(db, account, session=None):
    """Check every linked order, not just the current page of history."""
    target = account["_id"]
    counts = {"active_orders": 0, "open_complaints": 0, "refund_discrepancies": 0}
    examples = []
    # Aggregate ledger entries in MongoDB per order; never expose payment keys,
    # recipient addresses, or OTPs in this report.
    pipeline = [
        {"$match": {"customer_id": target}},
        {"$project": {"order_no": 1, "status": 1, "payment": 1, "refund_paise": 1}},
        {"$lookup": {"from": "wallet_transactions", "localField": "_id",
                     "foreignField": "order_id", "pipeline": [
                         {"$match": {"user_id": target}},
                         {"$group": {"_id": None,
                                    "paid": {"$sum": {"$cond": [
                                        {"$and": [{"$eq": ["$type", "debit"]},
                                                  {"$eq": ["$reason", "order_payment"]}]},
                                        "$amount_paise", 0]}},
                                    "refunded": {"$sum": {"$cond": [
                                        {"$and": [{"$eq": ["$type", "credit"]},
                                                  {"$eq": ["$reason", "refund"]}]},
                                        "$amount_paise", 0]}}}},
                     ], "as": "wallet"}},
        {"$lookup": {"from": "complaints", "localField": "_id",
                     "foreignField": "order_id", "pipeline": [
                         {"$group": {"_id": None,
                                     "open": {"$sum": {"$cond": [{"$eq": ["$status", "open"]}, 1, 0]}},
                                     "approved_refunds": {"$sum": {"$cond": [
                                         {"$and": [{"$eq": ["$status", "solved"]},
                                                   {"$eq": ["$decision.action", "refund"]}]},
                                         {"$ifNull": ["$decision.refund_paise", 0]}, 0]}}}},
                     ], "as": "support"}},
    ]
    cursor = await db.orders.aggregate(pipeline, session=session)
    async for order in cursor:
        status = order["status"]
        pay = order.get("payment") or {}
        money = (order["wallet"] or [{}])[0]
        support = (order["support"] or [{}])[0]
        paid, refunded = money.get("paid", 0), money.get("refunded", 0)
        recorded = order.get("refund_paise", 0)
        counts["open_complaints"] += support.get("open", 0)
        if status not in ("delivered", "cancelled"):
            counts["active_orders"] += 1
        issues = []
        if recorded != refunded:
            issues.append("Order refund total does not match wallet refund credits.")
        if support.get("approved_refunds", 0) > refunded:
            issues.append("Approved complaint refund is not fully credited.")
        if status == "cancelled":
            if pay.get("method") == "wallet":
                expected = pay.get("wallet_used_paise", 0)
                if expected <= 0 or paid != expected or refunded != paid:
                    issues.append("Cancelled prepaid order is not fully reconciled.")
            elif pay.get("method") == "cod":
                if paid or refunded or await db.cash_ledger.find_one(
                    {"order_id": order["_id"], "type": "collect"}, {"_id": 1}, session=session,
                ):
                    issues.append("Cancelled cash order has unexpected payment movements.")
            else:
                issues.append("Cancelled order has an unknown payment method.")
        if issues:
            counts["refund_discrepancies"] += 1
            if len(examples) < 25:
                examples.append({"_id": order["_id"], "order_no": order["order_no"],
                                 "issues": issues, "recorded_paise": recorded,
                                 "credited_paise": refunded})
    # Count direct customer complaints without a matching order as well.
    cursor = await db.complaints.aggregate([
        {"$match": {"raised_by": target, "status": "open"}},
        {"$lookup": {"from": "orders", "localField": "order_id", "foreignField": "_id",
                     "pipeline": [{"$match": {"customer_id": target}}, {"$project": {"_id": 1}}],
                     "as": "own_order"}},
        {"$match": {"own_order": {"$size": 0}}},
        {"$count": "n"},
    ], session=session)
    orphan = await cursor.to_list(1)
    counts["open_complaints"] += orphan[0]["n"] if orphan else 0
    balance = account.get("wallet_balance_paise", 0)
    blockers = []
    if counts["active_orders"]:
        blockers.append("Resolve active orders.")
    if counts["open_complaints"]:
        blockers.append("Resolve open complaints and associated refund decisions.")
    if counts["refund_discrepancies"]:
        blockers.append("Reconcile refund discrepancies before deletion.")
    if balance != 0:
        blockers.append("Review the non-zero demo wallet balance under the agreed settlement policy.")
    return {**counts, "wallet_balance_paise": balance, "blockers": blockers,
            "refund_examples": examples, "checks_clear": not blockers,
            "can_complete_deletion": False}


async def customer_detail(db, account, orders_page=1):
    target = account["_id"]
    query = {"customer_id": target}
    order_count = await db.orders.count_documents(query)
    orders = await db.orders.find(query, ORDER_FIELDS).sort(
        [("created_at", -1), ("_id", -1)]
    ).skip((orders_page - 1) * PAGE_SIZE).limit(PAGE_SIZE).to_list(PAGE_SIZE)
    requests = await db.data_requests.find({"user_id": target, "type": "delete"}).sort(
        [("created_at", -1), ("_id", -1)]
    ).limit(10).to_list(10)
    history = await db.audit_logs.find(
        {"target.type": "users", "target.id": target,
         "action": {"$in": ["users.block", "users.unblock"]}},
        {"action": 1, "reason": 1, "actor_id": 1, "created_at": 1},
    ).sort("created_at", -1).limit(20).to_list(20)
    checks = await deletion_checks(db, account)
    return {"account": account, "orders": orders, "order_count": order_count,
            "orders_page": orders_page, "page_size": PAGE_SIZE, "requests": requests,
            "action_history": history, "checks": checks}


def register_customer_routes(portal):
    @portal.get("/customers")
    async def list_customers(
        q: str = Query(default="", max_length=100),
        status: Literal["all", "active", "blocked", "pending", "rejected"] = "all",
        page: int = Query(default=1, ge=1, le=100000),
    ):
        db = get_db()
        query = {"role": "customer", "deleted_at": {"$exists": False}}
        if status != "all":
            query["status"] = status
        if q.strip():
            match = {"$regex": re.escape(q.strip()), "$options": "i"}
            query["$or"] = [{field: match} for field in ("name", "email", "phone")]
        total = await db.users.count_documents(query)
        rows = await db.users.find(query, ACCOUNT_FIELDS).sort(
            [("created_at", -1), ("_id", -1)]
        ).skip((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).to_list(PAGE_SIZE)
        return document({"rows": rows, "total": total, "page": page, "page_size": PAGE_SIZE})

    @portal.get("/customers/{customer_id}")
    async def get_customer(customer_id: str, page: int = Query(default=1, ge=1, le=100000)):
        db = get_db()
        account = await customer_account(db, oid(customer_id))
        return document(await customer_detail(db, account, page))

    @portal.get("/requests/{request_id}/review")
    async def get_deletion_review(request_id: str):
        db = get_db()
        request = await db.data_requests.find_one({"_id": oid(request_id), "type": "delete"})
        if not request:
            raise HTTPException(404, "Deletion request not found.")
        account = await customer_account(db, request["user_id"])
        history = await db.audit_logs.find(
            {"target.type": "data_requests", "target.id": request["_id"]},
            {"action": 1, "reason": 1, "created_at": 1, "after": 1},
        ).sort("created_at", -1).limit(20).to_list(20)
        return document({"request": request, "account": account,
                         "checks": await deletion_checks(db, account), "history": history})

    @portal.post("/requests/{request_id}/record-checks")
    async def record_deletion_checks(request_id: str, payload: ReasonInput,
                                     actor: dict = Depends(require_role("admin"))):
        db, target, reason = get_db(), oid(request_id), valid_reason(payload.reason)

        async def work(session):
            request = await db.data_requests.find_one(
                {"_id": target, "type": "delete", "status": "in_review"}, session=session,
            )
            if not request:
                raise HTTPException(409, "Start review before recording checks.")
            account = await customer_account(db, request["user_id"], session)
            checks = await deletion_checks(db, account, session)
            # Touch the reviewed request so a concurrent reject cannot commit
            # unnoticed. No change to lifecycle or financial records.
            result = await db.data_requests.update_one(
                {"_id": target, "status": "in_review"},
                {"$set": {"updated_at": utcnow()}}, session=session,
            )
            if result.matched_count != 1:
                raise HTTPException(409, "Request changed concurrently.")
            summary = {key: value for key, value in checks.items() if key != "refund_examples"}
            await audit(db, session, actor, "data_requests.check", "data_requests", target,
                        {"status": "in_review"}, {"status": "in_review", **summary}, reason)
            return document(checks)

        return await atomic(work)

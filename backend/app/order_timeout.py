"""Automatic acceptance expiry. No real payment provider or new collection."""
import asyncio
import hashlib
import logging

from bson import ObjectId
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from app.admin_operations import atomic, balance_change, order_money
from app.db.mongo import get_db
from app.routers import new_doc, utcnow

logger = logging.getLogger(__name__)
POLL_SECONDS = 15
TIMEOUT_REASON = "The kitchen did not accept the order before its deadline."
# Audit records require an actor ObjectId. Reserve the all-zero identifier for
# background services; actor_role makes clear that no human performed the action.
SYSTEM_ACTOR_ID = ObjectId("000000000000000000000000")
DEFAULT_TIMEOUT_MIN = 5
MAX_TIMEOUT_MIN = 1440


def valid_timeout_minutes(value):
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_TIMEOUT_MIN


class ReconciliationRequired(Exception):
    """A human must review the order; leave all money and status untouched."""


async def expire_order(target, cutoff):
    db = get_db()
    eligibility = {"_id": target, "status": "placed", "accept_by": {"$lte": cutoff}}

    async def work(session):
        order = await db.orders.find_one(eligibility, session=session)
        if order is None:
            return False
        if order.get("partner_id") is not None:
            raise ReconciliationRequired("An unaccepted order has an assigned partner.")
        if not await db.users.find_one({
            "_id": order["customer_id"], "role": "customer", "deleted_at": {"$exists": False},
        }, session=session):
            raise ReconciliationRequired("The customer account is unavailable.")

        paid, refunded = await order_money(db, session, order)
        payment = order["payment"]
        if await db.cash_ledger.find_one({"order_id": target, "type": "collect"}, session=session):
            raise ReconciliationRequired("The order already has a cash collection record.")
        if payment["method"] == "wallet":
            expected = payment["wallet_used_paise"]
            if expected <= 0 or paid != expected or refunded > paid:
                raise ReconciliationRequired("Wallet payment and refund records do not reconcile.")
            amount = paid - refunded
        elif payment["method"] == "cod" and paid == 0 and refunded == 0:
            amount = 0
        else:
            raise ReconciliationRequired("The payment method or wallet records do not reconcile.")

        now = utcnow()
        update = await db.orders.update_one(
            eligibility,
            {"$set": {"status": "cancelled", "cancelled_by": "timeout",
                      "cancel_reason": TIMEOUT_REASON, "updated_at": now,
                      "refund_paise": refunded + amount,
                      "payment.status": "refunded" if refunded + amount else "cancelled"},
             "$push": {"status_history": {"status": "cancelled", "at": now,
                                           "event": "Acceptance deadline elapsed"}}},
            session=session,
        )
        if not update.modified_count:
            return False
        if amount:
            balance = await balance_change(db, session, order["customer_id"], amount)
            await db.wallet_transactions.insert_one(new_doc(
                user_id=order["customer_id"], order_id=target, type="credit",
                reason="refund", amount_paise=amount, balance_after_paise=balance,
                idempotency_key="timeout-cancel:" + str(target), note=TIMEOUT_REASON,
            ), session=session)
        await db.notifications.insert_one(new_doc(
            user_id=order["customer_id"], type="order_status", title="Order timed out",
            order_id=target, link=f"/orders/{target}", read=False,
            body=f"Order {order['order_no']} was not accepted in time and was cancelled." +
                 (" Your demo wallet was refunded." if amount else ""),
        ), session=session)
        await db.audit_logs.insert_one(new_doc(
            actor_id=SYSTEM_ACTOR_ID, actor_role="system", action="orders.timeout",
            target={"type": "orders", "id": target},
            before={"status": "placed"}, after={"status": "cancelled", "refund_paise": refunded + amount},
            reason=TIMEOUT_REASON,
        ), session=session)
        # If a reconciliation issue had been reported and the evidence was fixed,
        # close its alert as part of the successful retry.
        await db.notifications.update_one(
            {"_id": reconciliation_alert_id(target), "type": "order_timeout_refund_issue", "alert_status": "open"},
            {"$set": {"alert_status": "handled", "updated_at": now}}, session=session,
        )
        return True

    return await atomic(work)


def reconciliation_alert_id(order_id):
    # Stable per-order ID so even multiple worker processes converge on one alert.
    return ObjectId(hashlib.sha256(f"timeout-reconciliation:{order_id}".encode()).hexdigest()[:24])


async def alert_reconciliation(db, order_id, reason):
    admin = await db.users.find_one({"role": "admin", "status": "active"}, {"_id": 1})
    if not admin:
        logger.warning("Order %s requires reconciliation but there is no active admin.", order_id)
        return
    try:
        await db.notifications.update_one(
            {"_id": reconciliation_alert_id(order_id)},
            {"$setOnInsert": new_doc(
                user_id=admin["_id"], type="order_timeout_refund_issue",
                title="Timed-out order needs review",
                body=f"Order {order_id}: {reason} No automatic cancellation or refund was applied.",
                order_id=order_id, read=False, alert_status="open",
            )}, upsert=True,
        )
    except DuplicateKeyError:
        # Another scanner already created the same deterministic notification.
        pass


async def sweep_expired_orders(cutoff=None):
    """Process all eligible orders one at a time; failed orders never block later ones."""
    db, cutoff = get_db(), cutoff or utcnow()
    cancelled = 0
    # Existing (status, accept_by) index serves this query; old orders with no
    # deadline don't match a date comparison. Stream rather than loading every row.
    cursor = db.orders.find(
        {"status": "placed", "accept_by": {"$lte": cutoff}}, {"_id": 1}
    ).sort("accept_by", 1).batch_size(100)
    try:
        async for order in cursor:
            target = order["_id"]
            try:
                if await expire_order(target, cutoff):
                    cancelled += 1
            except ReconciliationRequired as problem:
                try:
                    await alert_reconciliation(db, target, str(problem))
                except Exception:
                    logger.exception("Unable to create reconciliation alert for order %s", target)
            except HTTPException as problem:
                # A racing accept, customer cancellation or duplicate worker
                # can create a write conflict. A later scan rechecks the record.
                if problem.status_code != 409:
                    logger.warning("Timeout processing will retry order %s (%s)", target, problem.status_code)
            except Exception:
                logger.exception("Timeout processing will retry order %s", target)
    finally:
        await cursor.close()
    return cancelled


async def run_order_timeout_worker():
    """Run immediately at startup, then retry periodically while the API runs."""
    while True:
        try:
            await sweep_expired_orders()
        except Exception:
            logger.exception("Order timeout scan failed; will retry.")
        await asyncio.sleep(POLL_SECONDS)

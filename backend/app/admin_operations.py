"""Transactional operations for the fictional Bitezy wallet and admin workflows."""
from datetime import datetime, timedelta, timezone
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure
from app.core.deps import require_role
from app.core.responses import EnvelopeRoute
from app.db import mongo
from app.db.mongo import get_db
from app.partner_review import approval_issues, inspect_partner_documents
from app.routers import new_doc, oid, utcnow, new_delivery_code, queue_delivery_code, notify

ops = APIRouter(prefix="/admin/ops", dependencies=[Depends(require_role("admin"))], route_class=EnvelopeRoute)
PRE_PICKUP = ["placed","accepted","preparing","ready"]

class WalletInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str
    amount_paise: int = Field(strict=True,ge=-10_000_000,le=10_000_000)
    reason: str = Field(min_length=1,max_length=500)
    idempotency_key: UUID

class RefundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_paise: int = Field(strict=True,gt=0,le=10_000_000)
    reason: str = Field(min_length=1,max_length=500)

class ReasonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1,max_length=500)

class UnassignPartnerInput(ReasonInput):
    partner_id: str
    expected_updated_at: datetime
    expected_history_length: int = Field(strict=True, ge=1)


def valid_reason(value):
    if not isinstance(value, str): raise HTTPException(422,"A reason of 1–500 characters is required.")
    value=value.strip()
    if not value or len(value)>500: raise HTTPException(422,"A reason of 1–500 characters is required.")
    return value

async def atomic(work):
    if mongo.client is None: raise HTTPException(503,"Database unavailable.")
    try:
        async with mongo.client.start_session() as session:
            async with await session.start_transaction():
                return await work(session)
    except DuplicateKeyError:
        raise HTTPException(409,"Concurrent request detected. Retry the same action, not a new one.")
    except OperationFailure as exc:
        if exc.code in (112,251) or exc.has_error_label("TransientTransactionError") or exc.has_error_label("UnknownTransactionCommitResult"):
            raise HTTPException(409,"Concurrent or uncertain transaction. Retry the same action safely.")
        raise

async def notice(db, session, user_id, title, body):
    await db.notifications.insert_one(new_doc(user_id=user_id,type="admin_action",title=title,body=body,read=False),session=session)

async def audit(db, session, actor, action, target_type, target_id, before, after, reason):
    await db.audit_logs.insert_one(new_doc(actor_id=actor["_id"],actor_role=actor["role"],action=action,target={"type":target_type,"id":target_id},before=before,after=after,reason=reason),session=session)

async def balance_change(db,session,target,amount):
    q={"_id":target,"role":"customer","deleted_at":{"$exists":False}}
    if amount<0: q["wallet_balance_paise"]={"$gte":-amount}
    user=await db.users.find_one_and_update(q,{"$inc":{"wallet_balance_paise":amount},"$set":{"updated_at":utcnow()}},return_document=ReturnDocument.AFTER,session=session)
    if not user: raise HTTPException(409,"Customer unavailable or insufficient wallet balance.")
    return user["wallet_balance_paise"]

async def adjust_wallet(payload,actor):
    db=get_db(); target=oid(payload.user_id); amount=payload.amount_paise; reason=valid_reason(payload.reason)
    if amount==0: raise HTTPException(422,"Enter a non-zero amount.")
    key="admin-adjust:"+str(payload.idempotency_key)
    direction="credit" if amount>0 else "debit"
    async def work(session):
        previous=await db.wallet_transactions.find_one({"idempotency_key":key},session=session)
        if previous:
            if previous.get("user_id")!=target or previous.get("by_admin_id")!=actor["_id"] or previous.get("type")!=direction or previous.get("amount_paise")!=abs(amount) or previous.get("note")!=reason:
                raise HTTPException(409,"This retry key belongs to a different adjustment.")
            return {"balance_paise":previous["balance_after_paise"],"replayed":True}
        after=await balance_change(db,session,target,amount)
        await db.wallet_transactions.insert_one(new_doc(user_id=target,type=direction,amount_paise=abs(amount),reason="admin_adjust",balance_after_paise=after,by_admin_id=actor["_id"],idempotency_key=key,note=reason),session=session)
        await audit(db,session,actor,"wallet.adjust","users",target,{"balance_paise":after-amount},{"balance_paise":after},reason)
        await notice(db,session,target,"Demo wallet adjusted",reason)
        return {"balance_paise":after,"replayed":False}
    return await atomic(work)

@ops.post("/wallet-adjust")
async def wallet_endpoint(payload:WalletInput,actor:dict=Depends(require_role("admin"))):
    return await adjust_wallet(payload,actor)

async def order_money(db,session,order):
    q={"order_id":order["_id"],"user_id":order["customer_id"]}
    entries=await db.wallet_transactions.find(q,session=session).to_list(None)
    paid_wallet=sum(x["amount_paise"] for x in entries if x.get("type")=="debit" and x.get("reason")=="order_payment")
    refunded=sum(x["amount_paise"] for x in entries if x.get("type")=="credit" and x.get("reason")=="refund")
    return paid_wallet,refunded

async def credit_refund(db,session,order,actor,amount,key,reason):
    if amount<1: raise HTTPException(422,"Refund must be positive.")
    balance=await balance_change(db,session,order["customer_id"],amount)
    await db.wallet_transactions.insert_one(new_doc(user_id=order["customer_id"],type="credit",amount_paise=amount,reason="refund",order_id=order["_id"],by_admin_id=actor["_id"],balance_after_paise=balance,idempotency_key=key,note=reason),session=session)
    await notice(db,session,order["customer_id"],"Demo wallet refund",f"₹{amount//100}.{amount%100:02d} credited for order {order['order_no']}. {reason}")
    return balance

async def refund_complaint(complaint_id,payload,actor):
    db=get_db(); cid=oid(complaint_id); amount=payload.amount_paise; reason=valid_reason(payload.reason)
    key="complaint:"+str(cid)
    async def work(session):
        complaint=await db.complaints.find_one({"_id":cid},session=session)
        if not complaint: raise HTTPException(404,"Complaint not found.")
        previous=await db.wallet_transactions.find_one({"idempotency_key":key},session=session)
        if previous:
            decision=complaint.get("decision",{})
            if complaint["status"]!="solved" or decision.get("action")!="refund" or previous.get("user_id")!=complaint["raised_by"] or previous.get("order_id")!=complaint["order_id"] or previous.get("amount_paise")!=amount or previous.get("by_admin_id")!=actor["_id"] or decision.get("note")!=reason:
                raise HTTPException(409,"Complaint refund was already processed with different details.")
            return {"status":"solved","balance_paise":previous["balance_after_paise"],"replayed":True}
        if complaint["status"]!="open": raise HTTPException(409,"Complaint already decided.")
        from app.admin_support import case_context, refund_review
        context=await case_context(db,complaint,session)
        review=await refund_review(db,complaint,actor["_id"],session,context=context)
        if not review["eligible"]: raise HTTPException(409," ".join(review["blockers"]) or "Refund is not eligible.")
        order=context[1]
        refunded=review["credited_refunds_paise"]
        if amount>review["remaining_paise"]:
            raise HTTPException(409,f"Refund exceeds remaining eligible amount of {review['remaining_paise']} paise (tips excluded).")
        # Competing refunds for the same order write the same document, forcing a write conflict.
        await db.orders.update_one({"_id":order["_id"],"status":"delivered"},{"$set":{"refund_paise":refunded+amount}},session=session)
        result=await db.complaints.update_one({"_id":cid,"status":"open"},{"$set":{"status":"solved","resolution":reason,"decided_by":actor["_id"],"updated_at":utcnow(),"decision":{"action":"refund","refund_paise":amount,"by":actor["_id"],"at":utcnow(),"note":reason}}},session=session)
        if not result.modified_count: raise HTTPException(409,"Complaint changed concurrently.")
        balance=await credit_refund(db,session,order,actor,amount,key,reason)
        await audit(db,session,actor,"complaints.refund","complaints",cid,{"status":"open"},{"status":"solved","refund_paise":amount},reason)
        return {"status":"solved","balance_paise":balance,"replayed":False}
    return await atomic(work)

@ops.post("/refunds/{complaint_id}")
async def refund_endpoint(complaint_id:str,payload:RefundInput,actor:dict=Depends(require_role("admin"))):
    return await refund_complaint(complaint_id,payload,actor)

async def cancel_order(order_id,reason,actor):
    db=get_db(); target=oid(order_id); reason=valid_reason(reason)
    async def work(session):
        order=await db.orders.find_one({"_id":target},session=session)
        if not order: raise HTTPException(404,"Order not found.")
        if order["status"]=="cancelled" and order.get("cancelled_by")=="admin":
            return {"status":"cancelled","replayed":True,"refund_paise":order.get("refund_paise",0)}
        if order["status"] not in PRE_PICKUP: raise HTTPException(409,"Only orders before pickup may be cancelled.")
        paid_wallet,refunded=await order_money(db,session,order)
        method=order["payment"]["method"]
        if method=="wallet":
            expected=int(order["payment"]["wallet_used_paise"])
            if expected<=0 or paid_wallet!=expected or refunded>paid_wallet: raise HTTPException(409,"Wallet charge cannot be reconciled.")
            amount=paid_wallet-refunded
        elif method=="cod" and not paid_wallet: amount=0
        else: raise HTTPException(409,"Cannot reconcile order payment.")
        old=order["status"]; now=utcnow()
        update=await db.orders.update_one({"_id":target,"status":old},{"$set":{"status":"cancelled","cancelled_by":"admin","cancel_reason":reason,"updated_at":now,"refund_paise":refunded+amount},"$push":{"status_history":{"status":"cancelled","at":now,"by_user_id":actor["_id"],"by_role":"admin"}}},session=session)
        if not update.modified_count: raise HTTPException(409,"Order status changed.")
        if amount: await credit_refund(db,session,order,actor,amount,"admin-cancel:"+str(target),reason)
        await notice(db,session,order["customer_id"],"Order cancelled",reason)
        if order.get("partner_id"): await notice(db,session,order["partner_id"],"Assigned order cancelled",reason)
        await audit(db,session,actor,"orders.cancel","orders",target,{"status":old},{"status":"cancelled","refund_paise":amount},reason)
        return {"status":"cancelled","refund_paise":amount,"replayed":False}
    return await atomic(work)

@ops.post("/orders/{order_id}/cancel")
async def cancel_endpoint(order_id:str,payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    return await cancel_order(order_id,payload.reason,actor)

@ops.post("/orders/{order_id}/unassign")
async def unassign_partner(order_id: str, payload: UnassignPartnerInput,
                           actor: dict = Depends(require_role("admin"))):
    """Release the exact reviewed ready assignment without changing payment."""
    db = get_db()
    target, expected_partner = oid(order_id), oid(payload.partner_id)
    reason = valid_reason(payload.reason)

    async def work(session):
        order = await db.orders.find_one({"_id": target}, session=session)
        if not order:
            raise HTTPException(404, "Order not found.")
        if order["status"] != "ready":
            raise HTTPException(409, "Only a ready order can be unassigned before pickup.")
        now = utcnow()
        # Compare the reviewed partner and snapshot. History length also
        # detects a release/reclaim by the same rider, even in one timestamp tick.
        result = await db.orders.update_one(
            {"_id": target, "status": "ready", "partner_id": expected_partner,
             "updated_at": payload.expected_updated_at,
             "$expr": {"$eq": [{"$size": "$status_history"}, payload.expected_history_length]}},
            {"$set": {"partner_id": None, "updated_at": now},
             "$push": {"status_history": {"status": "ready", "at": now,
                                           "event": "admin_unassigned",
                                           "by_user_id": actor["_id"]}}},
            session=session,
        )
        if not result.modified_count:
            raise HTTPException(409, "Assignment changed. Refresh the order before retrying.")
        await audit(db, session, actor, "orders.unassign", "orders", target,
                    {"status": "ready", "partner_id": expected_partner},
                    {"status": "ready", "partner_id": None}, reason)
        await notice(db, session, expected_partner, "Delivery assignment removed",
                     f"You have been removed from order {order['order_no']}.")
        await notice(db, session, order["customer_id"], "Delivery partner update",
                     f"Order {order['order_no']} is ready and awaiting a delivery partner.")
        return {"status": "ready", "partner_id": None, "released": True}

    return await atomic(work)


class ReissueDeliveryCodeInput(UnassignPartnerInput):
    """The same reviewed order snapshot and reason, without exposing its code."""


@ops.post("/orders/{order_id}/reissue-delivery-otp")
async def reissue_delivery_code(order_id: str, payload: ReissueDeliveryCodeInput,
                                actor: dict = Depends(require_role("admin"))):
    db = get_db()
    target, expected_partner = oid(order_id), oid(payload.partner_id)
    reason = valid_reason(payload.reason)

    async def work(session):
        order = await db.orders.find_one({"_id": target}, session=session)
        if not order:
            raise HTTPException(404, "Order not found.")
        if order["status"] != "picked_up" or order.get("partner_id") != expected_partner:
            raise HTTPException(409, "Only the currently assigned picked-up order can receive a fresh code.")
        customer = await db.users.find_one({"_id": order["customer_id"]}, {"phone": 1, "email": 1}, session=session)
        old_hash = order.get("delivery_otp_hash")
        code, digest = new_delivery_code(old_hash)
        # Guarantee a changed timestamp even for a same-millisecond retry.
        previous = order["updated_at"]
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        now = max(utcnow(), previous + timedelta(milliseconds=1))
        update = await db.orders.update_one(
            {"_id": target, "status": "picked_up", "partner_id": expected_partner,
             "delivery_otp_hash": old_hash, "updated_at": payload.expected_updated_at,
             "$expr": {"$eq": [{"$size": "$status_history"}, payload.expected_history_length]}},
            {"$set": {"delivery_otp_hash": digest, "otp_attempts": 0,
                      "otp_locked": False, "updated_at": now}},
            session=session,
        )
        if not update.modified_count:
            raise HTTPException(409, "Order or delivery verification changed. Refresh before issuing a new code.")
        # Do not add a second picked-up stage: a reissue is an audit action,
        # not a new pickup, and must not change the customer delivery timeline.
        await queue_delivery_code(order, customer, code, session=session)
        await db.notifications.update_many(
            {"order_id": target, "type": "otp_failed", "alert_status": "open"},
            {"$set": {"alert_status": "handled", "read": True, "updated_at": now}}, session=session,
        )
        await audit(db, session, actor, "orders.reissue_delivery_otp", "orders", target,
                    {"status": "picked_up", "otp_attempts": order.get("otp_attempts", 0),
                     "otp_locked": bool(order.get("otp_locked"))},
                    {"status": "picked_up", "otp_attempts": 0, "otp_locked": False}, reason)
        await notify(order["customer_id"], "New delivery code issued",
                     f"A new code was issued for order {order['order_no']}. The previous code is no longer valid.",
                     link=f"/orders/{target}", session=session)
        await notice(db, session, expected_partner, "Delivery verification reset",
                     f"Verification was reset for order {order['order_no']}. Ask the recipient for the new code at handover.")
        return {"status": "picked_up", "otp_attempts": 0, "otp_locked": False, "reissued": True}

    return await atomic(work)


async def account_decision(target_id,action,reason,actor):
    db=get_db(); target=oid(target_id)
    if action not in {"approve","reject","reopen","block","unblock"}: raise HTTPException(404,"Unknown account action.")
    reason=valid_reason(reason or ("Application reviewed and approved" if action=="approve" else ""))
    async def work(session):
        account=await db.users.find_one({"_id":target,"role":{"$in":["customer","partner"]},"deleted_at":{"$exists":False}},session=session)
        if not account: raise HTTPException(404,"Customer or partner account not found.")
        role=account["role"]; old=account["status"]
        changed={}; unset={}
        before_audit={"status":old}
        after_audit={}
        if action in ("approve","reject"):
            if role!="partner" or old!="pending": raise HTTPException(409,"Only pending partner applications can be decided.")
            if action=="approve":
                documents=await inspect_partner_documents(db,account,actor["_id"],session)
                issues=approval_issues(account,documents)
                if issues: raise HTTPException(409," ".join(issues))
                status="active"; unset["partner.rejection_reason"]=""
                after_audit["reviewed_document_ids"]=[doc["_id"] for doc in documents]
            else: status="rejected"; changed["partner.rejection_reason"]=reason
            changed["partner.online"]=False
        elif action=="reopen":
            if role!="partner" or old!="rejected":
                raise HTTPException(409,"Only a rejected partner application can be reopened for corrections.")
            status="pending"
            # Preserve prior links in history and retain the file bytes. Clearing
            # only the current links allows the existing partner application API
            # to accept a corrected profile and fresh document upload.
            before_audit["document_ids"]=account.get("partner",{}).get("documents_file_ids",[])
            after_audit["document_ids"]=[]
            changed.update({"partner.documents_file_ids":[],"partner.online":False,
                            "partner.rejection_reason":reason,"failed_logins":0,"locked_until":None})
        elif action=="block":
            if old!="active": raise HTTPException(409,"Only active accounts can be blocked.")
            ref="customer_id" if role=="customer" else "partner_id"
            if await db.orders.find_one({ref:target,"status":{"$in":["placed","accepted","preparing","ready","picked_up"]}},session=session):
                raise HTTPException(409,"Resolve active orders before blocking.")
            order_ids=await db.orders.distinct("_id",{ref:target},session=session)
            if await db.complaints.find_one({"status":"open","$or":[{"raised_by":target},{"order_id":{"$in":order_ids}}]},session=session):
                raise HTTPException(409,"Resolve open complaints before blocking.")
            if role=="partner":
                if account.get("partner",{}).get("cash_in_hand_paise",0)>0 or await db.cash_ledger.find_one({"partner_id":target,"type":"deposit","status":{"$in":["pending","mismatch"]}},session=session):
                    raise HTTPException(409,"Reconcile partner cash before blocking.")
                changed["partner.online"]=False
            status="blocked"; changed["block_reason"]=reason
        else:
            if old!="blocked": raise HTTPException(409,"Only blocked accounts can be unblocked.")
            last=await db.audit_logs.find_one({"target.type":"users","target.id":target,"action":"users.block"},sort=[("created_at",-1)],session=session)
            if not last or (last.get("before") or {}).get("status")!="active":
                raise HTTPException(409,"Prior active status cannot be verified. Review the account with the team.")
            status="active"; unset["block_reason"]=""; changed["failed_logins"]=0; changed["locked_until"]=None
            if role=="partner": changed["partner.online"]=False
        changed.update(status=status,updated_at=utcnow())
        update={"$set":changed,"$inc":{"token_version":1}}
        if unset: update["$unset"]=unset
        result=await db.users.update_one({"_id":target,"role":role,"status":old},update,session=session)
        if not result.modified_count: raise HTTPException(409,"Account changed concurrently.")
        after_audit["status"]=status
        await audit(db,session,actor,"users."+action,"users",target,before_audit,after_audit,reason)
        await notice(db,session,target,"Account status updated",reason)
        return {"status":status}
    return await atomic(work)

@ops.post("/accounts/{target_id}/{action}")
async def account_endpoint(target_id:str,action:str,payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    return await account_decision(target_id,action,payload.reason,actor)

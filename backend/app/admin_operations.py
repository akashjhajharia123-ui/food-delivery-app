"""Transactional operations for the fictional Bitezy wallet and admin workflows."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure
from app.core.deps import require_role
from app.core.responses import EnvelopeRoute
from app.db import mongo
from app.db.mongo import get_db
from app.routers import new_doc, oid, utcnow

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

def valid_reason(value):
    value=(value or "").strip()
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
    await db.audit_logs.insert_one(new_doc(actor_id=actor["_id"],action=action,target={"type":target_type,"id":target_id},before=before,after=after,reason=reason),session=session)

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
    await notice(db,session,order["customer_id"],"Demo wallet refund",f"Refund credited for order {order['order_no']}.")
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
            if previous.get("amount_paise")!=amount or previous.get("by_admin_id")!=actor["_id"] or decision.get("note")!=reason:
                raise HTTPException(409,"Complaint refund was already processed with different details.")
            return {"status":"solved","balance_paise":previous["balance_after_paise"],"replayed":True}
        if complaint["status"]!="open": raise HTTPException(409,"Complaint already decided.")
        order=await db.orders.find_one({"_id":complaint["order_id"],"customer_id":complaint["raised_by"],"status":"delivered"},session=session)
        if not order: raise HTTPException(409,"Refund requires a delivered order belonging to the complainant.")
        paid_wallet,refunded=await order_money(db,session,order)
        payment=order.get("payment",{})
        if payment.get("method")=="wallet": paid=paid_wallet
        elif payment.get("method")=="cod":
            collection=await db.cash_ledger.find_one({"type":"collect","order_id":order["_id"]},session=session)
            if not collection: raise HTTPException(409,"No confirmed cash collection record for the order.")
            paid=int(collection.get("amount_paise",0))
        else: raise HTTPException(409,"Unsupported payment method.")
        cap=min(paid,int(order["bill"]["total_paise"]))
        if refunded+amount>cap: raise HTTPException(409,f"Refund exceeds remaining eligible amount of {max(0,cap-refunded)} paise (tips excluded).")
        # Competing refunds for the same order write the same document, forcing a write conflict.
        await db.orders.update_one({"_id":order["_id"],"status":"delivered"},{"$set":{"refund_paise":refunded+amount}},session=session)
        result=await db.complaints.update_one({"_id":cid,"status":"open"},{"$set":{"status":"solved","updated_at":utcnow(),"decision":{"action":"refund","refund_paise":amount,"by":actor["_id"],"at":utcnow(),"note":reason}}},session=session)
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

async def account_decision(target_id,action,reason,actor):
    db=get_db(); target=oid(target_id)
    if action not in {"approve","reject","block","unblock"}: raise HTTPException(404,"Unknown account action.")
    reason=valid_reason(reason or ("Application reviewed and approved" if action=="approve" else ""))
    async def work(session):
        account=await db.users.find_one({"_id":target,"role":{"$in":["customer","partner"]},"deleted_at":{"$exists":False}},session=session)
        if not account: raise HTTPException(404,"Customer or partner account not found.")
        role=account["role"]; old=account["status"]
        changed={}; unset={}
        if action in ("approve","reject"):
            if role!="partner" or old!="pending": raise HTTPException(409,"Only pending partner applications can be decided.")
            if action=="approve":
                details=account.get("partner",{}); vehicle=details.get("vehicle",{})
                if not details.get("documents_file_ids") or not vehicle.get("type") or not vehicle.get("number"): raise HTTPException(409,"Vehicle details and linked verification documents are required.")
                status="active"; unset["partner.rejection_reason"]=""
            else: status="rejected"; changed["partner.rejection_reason"]=reason
            changed["partner.online"]=False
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
        await audit(db,session,actor,"users."+action,"users",target,{"status":old},{"status":status},reason)
        await notice(db,session,target,"Account status updated",reason)
        return {"status":status}
    return await atomic(work)

@ops.post("/accounts/{target_id}/{action}")
async def account_endpoint(target_id:str,action:str,payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    return await account_decision(target_id,action,payload.reason,actor)

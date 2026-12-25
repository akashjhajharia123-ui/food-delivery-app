"""Admin support: existing complaints, private evidence, and recorded decisions."""
import re
from typing import Literal

from bson import ObjectId
from fastapi import Depends, HTTPException, Query

from app.admin_operations import ReasonInput, atomic, audit, notice, order_money, valid_reason
from app.core.deps import require_role
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import oid, utcnow

PAGE_SIZE = 25
MAX_BYTES = 5 * 1024 * 1024
PHOTO_TYPES = {"image/png", "image/jpeg"}
ORDER_FIELDS = {"order_no": 1, "customer_id": 1, "partner_id": 1, "status": 1,
                "bill.total_paise": 1, "payment.method": 1, "payment.wallet_used_paise": 1,
                "payment.to_collect_paise": 1, "payment.status": 1, "tip_paise": 1, "refund_paise": 1,
                "status_history.status": 1, "status_history.at": 1, "status_history.by_role": 1,
                "status_history.by_user_id": 1, "status_history.event": 1, "created_at": 1, "updated_at": 1}


async def case_context(db, complaint, session=None):
    reporter = await db.users.find_one({"_id": complaint["raised_by"], "deleted_at": {"$exists": False}},
                                         {"name": 1, "email": 1, "phone": 1, "status": 1, "role": 1},
                                         session=session)
    order = await db.orders.find_one({"_id": complaint["order_id"]}, ORDER_FIELDS, session=session)
    role = reporter.get("role") if reporter else None
    issue = None
    if role not in ("customer", "partner") or complaint.get("raised_by_role", role) != role:
        issue = "Reporter account or role cannot be verified."
    elif not order:
        issue = "Linked order is missing."
    elif role == "customer" and order["customer_id"] != reporter["_id"]:
        issue = "Complaint does not belong to this customer."
    elif role == "partner" and order.get("partner_id") != reporter["_id"]:
        # A previously assigned rider can still report an issue after a
        # release or reassignment if actual order history proves involvement.
        assigned = any(h.get("by_role") == "partner" and h.get("by_user_id") == reporter["_id"]
                       and h.get("status") in ("ready", "picked_up", "delivered")
                       for h in order.get("status_history", []))
        if not assigned:
            issue = "Partner assignment cannot be verified from this order."
    return reporter, order, role, issue


def photo_metadata(meta, owner):
    return meta.get("owner_id") == owner and meta.get("kind") == "complaint_photo" and meta.get("private") is True


async def inspect_evidence(db, complaint, actor_id, session=None):
    ids = list(dict.fromkeys(complaint.get("photo_file_ids") or []))
    links = {row["_id"]: row for row in await db.files.find(
        {"_id": {"$in": ids}}, session=session).to_list(None)}
    grid_ids = [(links.get(key) or {}).get("gridfs_id") or key for key in ids]
    physical = {row["_id"]: row for row in await db["fs.files"].find(
        {"_id": {"$in": grid_ids}}, {"filename": 1, "metadata": 1, "length": 1, "contentType": 1},
        session=session).to_list(None)}
    viewed = set(await db.audit_logs.distinct("after.file_id", {
        "actor_id": actor_id, "action": "complaints.evidence.view", "target.type": "complaints",
        "target.id": complaint["_id"], "after.file_id": {"$in": ids},
    }, session=session))
    output = []
    for key in ids:
        link = links.get(key)
        blob = physical.get((link or {}).get("gridfs_id") or key)
        metadata = (blob or {}).get("metadata") or {}
        mime = (link or {}).get("contentType") or metadata.get("contentType") or (blob or {}).get("contentType")
        issue = None
        if not isinstance(key, ObjectId) or not blob:
            issue = "Evidence bytes are missing."
        elif not photo_metadata(metadata, complaint["raised_by"]):
            issue = "Evidence ownership, privacy or kind is invalid."
        elif link and not photo_metadata(link.get("metadata") or {}, complaint["raised_by"]):
            issue = "Linked evidence metadata is invalid."
        elif not 0 < blob.get("length", 0) <= MAX_BYTES:
            issue = "Evidence must be nonempty and at most 5 MB."
        elif link and link.get("length") != blob.get("length"):
            issue = "Evidence length does not match stored bytes."
        elif mime not in PHOTO_TYPES:
            issue = "Evidence is not a supported complaint photo."
        elif metadata.get("contentType") and metadata["contentType"] != mime:
            issue = "Evidence content types do not match."
        output.append({"_id": key, "filename": (link or {}).get("filename") or
                       (blob or {}).get("filename") or "Complaint photo", "content_type": mime,
                       "length": (blob or {}).get("length"), "valid": issue is None,
                       "issue": issue, "viewed": key in viewed})
    return output


def evidence_blockers(evidence):
    result = []
    if any(not item["valid"] for item in evidence):
        result.append("One or more linked photos are missing, invalid or not owned by the reporter.")
    if any(item["valid"] and not item["viewed"] for item in evidence):
        result.append("Open every valid linked photo before approving this decision.")
    return result


async def refund_review(db, complaint, actor_id, session=None, context=None, evidence=None):
    """Compute the same eligibility used by the mutation, not a UI estimate."""
    if context is None:
        context = await case_context(db, complaint, session)
    reporter, order, role, linkage_issue = context
    if evidence is None:
        evidence = await inspect_evidence(db, complaint, actor_id, session)
    blockers = []
    if complaint["status"] != "open":
        blockers.append("Complaint is no longer open.")
    if linkage_issue:
        blockers.append(linkage_issue)
    if role != "customer":
        blockers.append("Only the customer on this order can receive a complaint refund.")
    blockers.extend(evidence_blockers(evidence))
    paid = refunded = remaining = bill = tip = 0
    # Never inspect another customer's financial records for a broken link.
    if order and role == "customer" and not linkage_issue:
        payment = order["payment"]
        bill, tip = order["bill"]["total_paise"], order.get("tip_paise", 0)
        debit, refunded = await order_money(db, session, order)
        collection = await db.cash_ledger.find_one(
            {"type": "collect", "order_id": order["_id"]}, session=session,
        )
        payment_issues = []
        if order["status"] != "delivered":
            blockers.append("Refund requires a delivered order; use the existing cancellation workflow before pickup.")
        elif payment.get("method") == "wallet":
            paid = debit
            if paid <= 0 or paid != payment.get("wallet_used_paise") or paid != bill + tip or collection:
                payment_issues.append("Wallet charge or cash evidence does not match the bill plus tip.")
        elif payment.get("method") == "cod":
            paid = (collection or {}).get("amount_paise", 0)
            if not collection or not order.get("partner_id") or collection.get("partner_id") != order["partner_id"] \
                    or paid <= 0 or paid != payment.get("to_collect_paise") or paid != bill + tip or debit:
                payment_issues.append("Cash collection is missing or does not match the assigned partner and amount.")
        else:
            payment_issues.append("Unsupported payment method.")
        if refunded != order.get("refund_paise", 0):
            payment_issues.append("Credited refunds do not match the order's recorded refund total.")
        approved = await db.complaints.aggregate([
            {"$match": {"order_id": order["_id"], "status": "solved", "decision.action": "refund"}},
            {"$group": {"_id": None, "amount": {"$sum": {"$ifNull": ["$decision.refund_paise", 0]}}}},
        ], session=session)
        rows = await approved.to_list(1)
        if rows and rows[0]["amount"] > refunded:
            payment_issues.append("An approved complaint refund has not been fully credited.")
        cap = min(paid, bill)
        if refunded > cap and order["status"] == "delivered":
            payment_issues.append("Existing refunds exceed the eligible bill amount.")
        if not payment_issues and order["status"] == "delivered":
            remaining = max(0, cap - refunded)
        blockers.extend(payment_issues)
        if order["status"] == "delivered" and not payment_issues and remaining == 0:
            blockers.append("No refundable bill balance remains.")
    return {"eligible": not blockers and remaining > 0, "blockers": blockers,
            "verified_payment_paise": paid, "bill_paise": bill, "tip_paise": tip,
            "credited_refunds_paise": refunded, "remaining_paise": remaining}


async def decide_nonfinancial(complaint_id, action, reason, actor):
    """Resolve ordinary support issues without inventing a replacement or refund."""
    if action not in ("reject", "replacement", "resolve"):
        raise HTTPException(422, "Unknown complaint decision.")
    db, target, reason = get_db(), oid(complaint_id), valid_reason(reason)
    async def work(session):
        complaint = await db.complaints.find_one({"_id": target}, session=session)
        if not complaint:
            raise HTTPException(404, "Complaint not found.")
        if complaint["status"] != "open" or complaint.get("decision"):
            raise HTTPException(409, "Complaint already decided.")
        reporter, order, role, problem = await case_context(db, complaint, session)
        if problem:
            raise HTTPException(409, problem)
        evidence = await inspect_evidence(db, complaint, actor["_id"], session)
        if action == "replacement":
            if role != "customer" or order["status"] != "delivered":
                raise HTTPException(409, "Replacement is only an agreed arrangement for a delivered customer order.")
            issues = evidence_blockers(evidence)
            if issues:
                raise HTTPException(409, " ".join(issues))
        if action == "resolve" and any(item["valid"] and not item["viewed"] for item in evidence):
            raise HTTPException(409, "Open every valid linked photo before resolving the issue.")
        status = "rejected" if action == "reject" else "solved"
        now = utcnow()
        changes = {"status": status, "resolution": reason, "decided_by": actor["_id"], "updated_at": now}
        # The shared decision enum does not include a generic resolution.
        # Use the existing resolution and decided_by fields instead; do not
        # mislabel a partner issue as a refund or replacement.
        if action != "resolve":
            changes["decision"] = {"action": action, "refund_paise": 0, "by": actor["_id"],
                                   "at": now, "note": reason}
        result = await db.complaints.update_one(
            {"_id": target, "status": "open"}, {"$set": changes}, session=session)
        if not result.modified_count:
            raise HTTPException(409, "Complaint changed concurrently.")
        await audit(db, session, actor, "complaints."+action, "complaints", target,
                    {"status": "open"}, {"status": status, "resolution": reason, "refund_paise": 0}, reason)
        await notice(db, session, reporter["_id"], "Support request "+("rejected" if action == "reject" else "resolved"),
                     f"{complaint['ticket_no']}: {reason}")
        return {"status": status}
    return await atomic(work)


async def page_result(collection, pipeline, sort, page):
    cursor = await collection.aggregate([*pipeline, {"$facet": {
        "rows": [{"$sort": sort}, {"$skip": (page-1)*PAGE_SIZE}, {"$limit": PAGE_SIZE}],
        "count": [{"$count": "total"}],
    }}])
    result = (await cursor.to_list(1) or [{"rows": [], "count": []}])[0]
    return document({"rows": result["rows"], "total": result["count"][0]["total"] if result["count"] else 0,
                     "page": page, "page_size": PAGE_SIZE})


def register_support_routes(portal):
    @portal.get("/complaints")
    async def support_cases(status: Literal["all", "open", "solved", "rejected"] = "all",
                            reporter: Literal["all", "customer", "partner"] = "all",
                            q: str = Query(default="", max_length=100),
                            page: int = Query(default=1, ge=1, le=100000)):
        db = get_db()
        pipeline = [{"$match": {"status": status} if status != "all" else {}},
            {"$lookup": {"from": "orders", "localField": "order_id", "foreignField": "_id",
                         "pipeline": [{"$project": {"order_no": 1, "status": 1}}], "as": "order"}},
            {"$lookup": {"from": "users", "localField": "raised_by", "foreignField": "_id",
                         "pipeline": [{"$project": {"name": 1, "role": 1}}], "as": "person"}},
            {"$set": {"order": {"$arrayElemAt": ["$order", 0]}, "person": {"$arrayElemAt": ["$person", 0]}}},
            {"$set": {"reporter_role": {"$ifNull": ["$person.role", "$raised_by_role"]}}},
        ]
        if reporter != "all":
            pipeline.append({"$match": {"reporter_role": reporter}})
        if q.strip():
            match = {"$regex": re.escape(q.strip()), "$options": "i"}
            pipeline.append({"$match": {"$or": [{k: match} for k in (
                "ticket_no", "type", "description", "order.order_no", "person.name")]}})
        pipeline.append({"$project": {"ticket_no": 1, "order_id": 1, "raised_by": 1,
                                     "status": 1, "type": 1, "description": 1, "created_at": 1,
                                     "decision.action": 1, "resolution": 1, "photo_file_ids": 1,
                                     "order": 1, "reporter_role": 1, "person.name": 1}})
        return await page_result(db.complaints, pipeline, {"created_at": -1, "_id": -1}, page)

    @portal.get("/complaints/{complaint_id}")
    async def support_detail(complaint_id: str, actor: dict = Depends(require_role("admin"))):
        db, target = get_db(), oid(complaint_id)
        complaint = await db.complaints.find_one({"_id": target})
        if not complaint:
            raise HTTPException(404, "Complaint not found.")
        context = await case_context(db, complaint)
        reporter, order, role, problem = context
        evidence = await inspect_evidence(db, complaint, actor["_id"])
        refund = await refund_review(db, complaint, actor["_id"], context=context, evidence=evidence)
        history = await db.audit_logs.find({"target.type": "complaints", "target.id": target},
            {"action": 1, "reason": 1, "after": 1, "created_at": 1}).sort("created_at", -1).limit(20).to_list(20)
        opened = complaint["status"] == "open" and not complaint.get("decision") and not problem
        return document({"complaint": complaint, "reporter": reporter, "order": order, "reporter_role": role,
                         "linkage_issue": problem, "evidence": evidence, "evidence_issues": evidence_blockers(evidence),
                         "refund": refund, "can_reject": opened,
                         "can_resolve": opened and not any(x["valid"] and not x["viewed"] for x in evidence),
                         "can_replace": opened and role == "customer" and order["status"] == "delivered"
                         and not evidence_blockers(evidence), "history": history})

    @portal.get("/complaints/{complaint_id}/evidence/{file_id}")
    async def complaint_evidence(complaint_id: str, file_id: str, actor: dict = Depends(require_role("admin"))):
        db, target, file_key = get_db(), oid(complaint_id), oid(file_id)
        complaint = await db.complaints.find_one({"_id": target})
        if not complaint or file_key not in (complaint.get("photo_file_ids") or []):
            raise HTTPException(404, "Evidence is not linked to this complaint.")
        evidence = await inspect_evidence(db, complaint, actor["_id"])
        item = next((x for x in evidence if x["_id"] == file_key and x["valid"]), None)
        if not item:
            raise HTTPException(409, "Evidence ownership or file metadata could not be verified.")
        from app.admin_media import read_file
        response = await read_file(file_id, actor)
        if response.media_type not in PHOTO_TYPES or response.media_type != item["content_type"]:
            raise HTTPException(415, "Complaint photo bytes do not match verified metadata.")
        from app.routers import record_audit
        await record_audit(actor, "complaints.evidence.view", "complaints", target,
                           after={"file_id": file_key, "content_type": response.media_type})
        return response

    @portal.post("/complaints/{complaint_id}/resolve")
    async def resolve_case(complaint_id: str, payload: ReasonInput, actor: dict = Depends(require_role("admin"))):
        return await decide_nonfinancial(complaint_id, "resolve", payload.reason, actor)

    @portal.get("/reviews")
    async def support_reviews(kind: Literal["all", "food", "partner"] = "all",
                              visibility: Literal["all", "visible", "hidden"] = "all",
                              q: str = Query(default="", max_length=100), page: int = Query(default=1, ge=1, le=100000)):
        db = get_db()
        pipeline = [
            {"$match": {"$or": [{"food_review": {"$exists": True}}, {"partner_review": {"$exists": True}}]}},
            {"$project": {"order_no": 1, "created_at": 1, "reviews": [
                {"kind": "food", "review": "$food_review"}, {"kind": "partner", "review": "$partner_review"}]}},
            {"$unwind": "$reviews"}, {"$match": {"reviews.review.stars": {"$exists": True}}},
        ]
        if kind != "all":
            pipeline.append({"$match": {"reviews.kind": kind}})
        if visibility != "all":
            pipeline.append({"$match": {"reviews.review.hidden": True if visibility == "hidden" else {"$ne": True}}})
        if q.strip():
            match = {"$regex": re.escape(q.strip()), "$options": "i"}
            pipeline.append({"$match": {"$or": [{"order_no": match}, {"reviews.review.text": match}]}})
        pipeline.append({"$project": {"_id": {"$concat": [{"$toString": "$_id"}, "-", "$reviews.kind"]},
            "order_id": "$_id", "order_no": 1, "kind": "$reviews.kind", "stars": "$reviews.review.stars",
            "text": "$reviews.review.text", "hidden": "$reviews.review.hidden",
            "hide_reason": "$reviews.review.hide_reason",
            "created_at": {"$ifNull": ["$reviews.review.created_at", "$created_at"]}}})
        return await page_result(db.orders, pipeline, {"created_at": -1, "_id": -1}, page)

    @portal.get("/reviews/{order_id}/{kind}")
    async def review_detail(order_id: str, kind: Literal["food", "partner"]):
        db, target, field = get_db(), oid(order_id), kind+"_review"
        order = await db.orders.find_one({"_id": target, field: {"$exists": True}},
                                        {"order_no": 1, "status": 1, field: 1})
        if not order or not order.get(field):
            raise HTTPException(404, "Review not found.")
        history = await db.audit_logs.find({"target.type": "orders", "target.id": target,
            "action": {"$in": ["reviews.hide", "reviews.restore"]},
            "$or": [{"before.kind": kind}, {"after.kind": kind}]},
            {"action": 1, "reason": 1, "before": 1, "after": 1, "created_at": 1}
        ).sort("created_at", -1).limit(20).to_list(20)
        return document({"order_no": order["order_no"], "order_status": order["status"],
                         "review": order[field], "kind": kind, "history": history})

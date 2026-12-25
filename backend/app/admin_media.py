"""Admin-only files, review moderation, operational alerts and request review."""
import secrets
from typing import Literal
from bson import ObjectId
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, Response
from gridfs import AsyncGridFSBucket
from gridfs.errors import NoFile
from app.core.deps import require_role
from app.core.responses import EnvelopeRoute
from app.core.serialization import document
from app.db.mongo import get_db
from app.routers import new_doc, oid, utcnow, record_audit
from app.admin_operations import atomic, audit, notice, ReasonInput, valid_reason

media=APIRouter(prefix="/admin/media",dependencies=[Depends(require_role("admin"))],route_class=EnvelopeRoute)
MAX_BYTES=5*1024*1024

def identify(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png","png"
    if data.startswith(b"\xff\xd8\xff"): return "image/jpeg","jpg"
    if data.startswith(b"%PDF-"): return "application/pdf","pdf"
    raise HTTPException(415,"Only PNG, JPEG or PDF files are supported.")

@media.post("/meals/{meal_id}/photo",status_code=201)
async def meal_photo(meal_id:str,file:UploadFile=File(...),actor:dict=Depends(require_role("admin"))):
    db=get_db(); item=oid(meal_id)
    if not await db.menu_items.find_one({"_id":item,"deleted":{"$ne":True}}): raise HTTPException(404,"Active meal not found.")
    raw=await file.read(MAX_BYTES+1)
    if not raw or len(raw)>MAX_BYTES: raise HTTPException(413,"Choose an image between 1 byte and 5 MB.")
    mime,ext=identify(raw)
    if mime not in {"image/png","image/jpeg"} or file.content_type!=mime: raise HTTPException(415,"Choose a valid PNG or JPEG image.")
    bucket=AsyncGridFSBucket(db)
    filename="meal-"+secrets.token_hex(12)+"."+ext
    metadata={"kind":"meal_photo","owner_id":actor["_id"],"private":False}
    # GridFS does not support transactions: upload bytes first, then atomically link metadata.
    grid_id=await bucket.upload_from_stream(filename,raw,metadata={**metadata,"contentType":mime})
    file_id=ObjectId()
    async def link(session):
        before=await db.menu_items.find_one({"_id":item,"deleted":{"$ne":True}},session=session)
        if not before: raise HTTPException(409,"Meal was archived. No photo was attached.")
        await db.files.insert_one(new_doc(_id=file_id,filename=filename,contentType=mime,length=len(raw),metadata=metadata,gridfs_id=grid_id),session=session)
        updated=await db.menu_items.update_one({"_id":item,"deleted":{"$ne":True}},{"$set":{"photo_file_id":file_id,"updated_at":utcnow()}},session=session)
        if not updated.matched_count: raise HTTPException(409,"Meal changed during upload.")
        await audit(db,session,actor,"menu_items.photo","menu_items",item,{"photo_file_id":before.get("photo_file_id")},{"photo_file_id":file_id},"Meal photo attached")
        return {"file_id":str(file_id),"content_type":mime,"length":len(raw)}
    # Retain bytes on uncertain transaction outcome rather than risk deleting a committed image.
    # Orphan cleanup is explicitly a later maintenance task.
    return await atomic(link)

async def linked_legacy_file(db,target):
    # Earlier drafts stored raw GridFS IDs directly on records.
    for coll,query in [
        (db.users,{"role":"partner","partner.documents_file_ids":target}),
        (db.complaints,{"photo_file_ids":target}),
        (db.orders,{"$or":[{"proof_photo_id":target},{"drop_photo_file_id":target}]}),
        (db.menu_items,{"photo_file_id":target}),
        (db.categories,{"image_file_id":target}),
    ]:
        if await coll.find_one(query,{"_id":1}): return True
    return False

@media.get("/files/{file_id}")
async def read_file(file_id:str,actor:dict=Depends(require_role("admin"))):
    db=get_db(); target=oid(file_id)
    logical=await db.files.find_one({"_id":target})
    if logical: grid_id=logical.get("gridfs_id") or target
    elif await linked_legacy_file(db,target): grid_id=target
    else: raise HTTPException(404,"Linked file not found.")
    record=await db["fs.files"].find_one({"_id":grid_id},{"length":1})
    if not record: raise HTTPException(404,"File bytes not found.")
    if record["length"]>MAX_BYTES: raise HTTPException(413,"File exceeds the admin preview limit.")
    try:
        stream=await AsyncGridFSBucket(db).open_download_stream(grid_id)
        raw=await stream.read(MAX_BYTES+1)
    except NoFile:
        raise HTTPException(404,"File bytes not found.")
    if len(raw)>MAX_BYTES: raise HTTPException(413,"File exceeds the admin preview limit.")
    mime,ext=identify(raw)
    await record_audit(actor,"files.view","files",target,after={"content_type":mime})
    # Do not allow arbitrary HTML/SVG or attacker-supplied response names.
    disposition="attachment" if mime=="application/pdf" else "inline"
    return Response(content=raw,media_type=mime,headers={"Content-Disposition":f'{disposition}; filename="bitezy-file.{ext}"',"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})

@media.get("/reviews")
async def reviews():
    query={"$or":[{"food_review":{"$exists":True}},{"partner_review":{"$exists":True}}]}
    docs=await get_db().orders.find(query,{"order_no":1,"food_review":1,"partner_review":1,"created_at":1}).sort("created_at",-1).limit(500).to_list(500)
    return document(docs)

@media.post("/reviews/{order_id}/{kind}/{action}")
async def moderate(order_id:str,kind:Literal["food","partner"],action:Literal["hide","restore"],payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    db=get_db(); target=oid(order_id); reason=valid_reason(payload.reason); field=kind+"_review"
    async def work(session):
        query={"_id":target,field:{"$exists":True},field+".hidden":True if action=="restore" else {"$ne":True}}
        order=await db.orders.find_one(query,{"customer_id":1,"order_no":1},session=session)
        if not order: raise HTTPException(409,"Review not found or already in the requested state.")
        changes={"$set":{field+".hidden":action=="hide"}}
        if action=="hide": changes["$set"][field+".hide_reason"]=reason
        else: changes["$unset"]={field+".hide_reason":""}
        result=await db.orders.update_one(query,changes,session=session)
        if not result.modified_count: raise HTTPException(409,"Review not found or already in the requested state.")
        await audit(db,session,actor,"reviews."+action,"orders",target,{"kind":kind,"hidden":action=="restore"},{"kind":kind,"hidden":action=="hide"},reason)
        await notice(db,session,order["customer_id"],"Review "+("hidden" if action=="hide" else "restored"),
                     f"{order['order_no']} {kind} review: {reason}")
        return {"hidden":action=="hide"}
    return await atomic(work)

@media.post("/alerts/{alert_id}/ack")
async def acknowledge(alert_id:str,payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    db=get_db(); target=oid(alert_id); reason=valid_reason(payload.reason)
    async def work(session):
        changed=await db.notifications.update_one({"_id":target,"alert_status":"open"},{"$set":{"alert_status":"handled","read":True,"updated_at":utcnow()}},session=session)
        if not changed.modified_count: raise HTTPException(409,"Open alert not found.")
        await audit(db,session,actor,"alerts.ack","notifications",target,{"alert_status":"open"},{"alert_status":"handled"},reason)
        return {"alert_status":"handled"}
    return await atomic(work)

@media.post("/requests/{request_id}/{action}")
async def review_request(request_id:str,action:Literal["review","reject"],payload:ReasonInput,actor:dict=Depends(require_role("admin"))):
    db=get_db(); target=oid(request_id); reason=valid_reason(payload.reason)
    async def work(session):
        request=await db.data_requests.find_one({"_id":target},session=session)
        allowed=["pending"] if action=="review" else ["pending","in_review"]
        if not request or request["status"] not in allowed: raise HTTPException(409,"Request cannot move to this status.")
        status="in_review" if action=="review" else "rejected"
        changed=await db.data_requests.update_one({"_id":target,"status":request["status"]},{"$set":{"status":status,"updated_at":utcnow()}},session=session)
        if not changed.modified_count: raise HTTPException(409,"Request changed concurrently.")
        await audit(db,session,actor,"data_requests."+action,"data_requests",target,{"status":request["status"]},{"status":status},reason)
        await notice(db,session,request["user_id"],"Account request "+status.replace("_"," "),reason)
        return {"status":status}
    return await atomic(work)

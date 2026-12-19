"""Use food_delivery_test only, as configured by the shared fixture."""
import base64
from datetime import timedelta
import pytest
from bson import ObjectId
from app.db.mongo import get_db
from app.routers import new_doc, utcnow
from tests.conftest import ADMIN, sign_up_customer
from tests.test_admin_operations import customer_and_admin, seeded_order

pytestmark = pytest.mark.anyio
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aY6kAAAAASUVORK5CYII=")

async def test_photo_upload_and_admin_only_preview(client):
    assert (await client.get("/admin/media/files/"+str(ObjectId()))).status_code == 401
    await customer_and_admin(client)
    db = get_db()
    meal = await db.menu_items.find_one({"item_type": "meal"})
    path = "/admin/media/meals/"+str(meal["_id"])+"/photo"
    bad = await client.post(path, files={"file": ("bad.png", b"<html>bad</html>", "image/png")})
    assert bad.status_code == 415
    response = await client.post(path, files={"file": ("demo.png", PNG, "image/png")})
    assert response.status_code == 201, response.text
    file_id = ObjectId(response.json()["data"]["file_id"])
    assert (await db.menu_items.find_one({"_id": meal["_id"]}))["photo_file_id"] == file_id
    meta = await db.files.find_one({"_id": file_id})
    assert meta["metadata"]["kind"] == "meal_photo"
    response = await client.get("/admin/media/files/"+str(file_id))
    assert response.status_code == 200 and response.content == PNG
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    await sign_up_customer(client, email="other@example.com")
    assert (await client.get("/admin/media/files/"+str(file_id))).status_code == 403
    assert (await client.post(path, files={"file": ("demo.png", PNG, "image/png")})).status_code == 403

async def test_review_hide_restore_and_repeat_guard(client):
    customer = await customer_and_admin(client)
    db = get_db()
    order = await seeded_order(customer, "delivered")
    await db.orders.update_one({"_id": order}, {"$set": {"food_review": {"stars": 4, "text": "Demo", "hidden": False}}})
    results = await client.get("/admin/media/reviews")
    assert results.status_code == 200 and len(results.json()["data"]) == 1
    path = "/admin/media/reviews/"+str(order)+"/food"
    assert (await client.post(path+"/hide", json={"reason":"Demo moderation"})).status_code == 200
    assert (await client.post(path+"/hide", json={"reason":"Repeat action"})).status_code == 409
    review = (await db.orders.find_one({"_id":order}))["food_review"]
    assert review["hidden"] is True and review["text"] == "Demo"
    assert (await client.post(path+"/restore", json={"reason":"Review restored"})).status_code == 200
    review = (await db.orders.find_one({"_id":order}))["food_review"]
    assert review["hidden"] is False and "hide_reason" not in review
    assert (await db.audit_logs.count_documents({"target.id":order,"action":{"$in":["reviews.hide","reviews.restore"]}})) == 2

async def test_alert_ack_and_data_request_review(client):
    customer = await customer_and_admin(client)
    db = get_db()
    admin = await db.users.find_one({"role":"admin"})
    alert = (await db.notifications.insert_one(new_doc(user_id=admin["_id"],type="otp_failed",title="Demo alert",body="Demo",read=False,alert_status="open"))).inserted_id
    path = "/admin/media/alerts/"+str(alert)+"/ack"
    assert (await client.post(path,json={"reason":"Reviewed"})).status_code == 200
    assert (await client.post(path,json={"reason":"Already reviewed"})).status_code == 409
    assert (await db.notifications.find_one({"_id":alert}))["alert_status"] == "handled"
    req = (await db.data_requests.insert_one(new_doc(user_id=customer,type="delete",status="pending",due_at=utcnow()+timedelta(days=7)))).inserted_id
    path = "/admin/media/requests/"+str(req)
    assert (await client.post(path+"/review",json={"reason":"Check outstanding orders"})).status_code == 200
    assert (await client.post(path+"/reject",json={"reason":"Demo request declined"})).status_code == 200
    assert (await db.data_requests.find_one({"_id":req}))["status"] == "rejected"
    assert await db.users.count_documents({"_id":customer}) == 1
    assert await db.notifications.count_documents({"user_id":customer,"type":"admin_action"}) == 2

"""Integration tests; use the existing disposable food_delivery_test replica set."""
import pytest
from uuid import uuid4
from app.db.mongo import get_db
from app.routers import new_doc,utcnow
from tests.conftest import ADMIN,sign_up_customer

pytestmark=pytest.mark.anyio

async def customer_and_admin(client):
    await sign_up_customer(client)
    user=await get_db().users.find_one({"email":"riya@example.com"})
    assert (await client.post("/auth/login",json=ADMIN)).status_code==200
    return user["_id"]

async def seeded_order(customer,status):
    db=get_db(); dish=await db.menu_items.find_one({"item_type":"meal"})
    pickup=(await db.settings.find_one({"_id":"platform"}))["default_pickup_address"]
    order=new_doc(order_no="TEST-"+str(uuid4()),customer_id=customer,partner_id=None,
        items=[{"menu_item_id":dish["_id"],"qty":1,"name":dish["name"],"price_paise":9000,"line_total_paise":9000,"meals":[{"menu_item_id":dish["_id"],"name":dish["name"],"restaurant_name":dish["restaurant_name"]}]}],
        bill={"total_paise":9000,"items_paise":9000},payment={"method":"wallet","wallet_used_paise":10000,"to_collect_paise":0,"status":"pending"},
        status=status,pickup_address=pickup,address=pickup,status_history=[{"status":status,"at":utcnow(),"by_user_id":customer}],refund_paise=0,tip_paise=1000)
    oid=(await db.orders.insert_one(order)).inserted_id
    await db.wallet_transactions.insert_one(new_doc(user_id=customer,type="debit",amount_paise=10000,reason="order_payment",balance_after_paise=0,idempotency_key="test-"+str(oid),order_id=oid))
    return oid

async def complaint_for(customer,order):
    return (await get_db().complaints.insert_one(new_doc(ticket_no="TEST-"+str(uuid4()),order_id=order,raised_by=customer,raised_by_role="customer",type="other",status="open",description="Demo claim"))).inserted_id

async def test_wallet_idempotency_and_overdraw(client):
    customer=await customer_and_admin(client); db=get_db()
    p={"user_id":str(customer),"amount_paise":10000,"reason":"Demo credit","idempotency_key":str(uuid4())}
    a=await client.post("/admin/ops/wallet-adjust",json=p); assert a.status_code==200,a.text
    b=await client.post("/admin/ops/wallet-adjust",json=p); assert b.status_code==200 and b.json()["data"]["replayed"]
    assert (await db.users.find_one({"_id":customer}))["wallet_balance_paise"]==10000
    assert (await client.post("/admin/ops/wallet-adjust",json={**p,"amount_paise":20000})).status_code==409
    assert (await client.post("/admin/ops/wallet-adjust",json={**p,"amount_paise":-10001,"idempotency_key":str(uuid4())})).status_code==409
    assert (await client.post("/admin/wallet/adjust",json={"user_id":str(customer),"amount_paise":50,"reason":"Legacy missing key"})).status_code==422
    assert await db.wallet_transactions.count_documents({"reason":"admin_adjust"})==1

async def test_refund_once_and_cumulative_cap(client):
    customer=await customer_and_admin(client); db=get_db()
    order=await seeded_order(customer,"delivered"); c=await complaint_for(customer,order)
    payload={"amount_paise":5000,"reason":"Demo refund"}
    a=await client.post("/admin/ops/refunds/"+str(c),json=payload); assert a.status_code==200,a.text
    b=await client.post("/admin/ops/refunds/"+str(c),json=payload); assert b.status_code==200 and b.json()["data"]["replayed"]
    c2=await complaint_for(customer,order)
    assert (await client.post("/admin/ops/refunds/"+str(c2),json={**payload,"amount_paise":5000})).status_code==409
    assert (await client.post("/admin/ops/refunds/"+str(c2),json={**payload,"amount_paise":4000})).status_code==200
    assert (await db.users.find_one({"_id":customer}))["wallet_balance_paise"]==9000
    assert await db.wallet_transactions.count_documents({"order_id":order,"reason":"refund"})==2

async def test_cancel_once_includes_prepaid_tip(client):
    customer=await customer_and_admin(client); db=get_db(); order=await seeded_order(customer,"accepted")
    url="/admin/ops/orders/"+str(order)+"/cancel"
    a=await client.post(url,json={"reason":"Demo cancellation"}); assert a.status_code==200,a.text
    b=await client.post(url,json={"reason":"Demo cancellation"}); assert b.status_code==200 and b.json()["data"]["replayed"]
    assert (await db.users.find_one({"_id":customer}))["wallet_balance_paise"]==10000
    assert (await db.orders.find_one({"_id":order}))["status"]=="cancelled"
    assert await db.wallet_transactions.count_documents({"order_id":order,"reason":"refund"})==1

async def test_account_block_guard_and_unblock(client):
    customer=await customer_and_admin(client); order=await seeded_order(customer,"placed")
    path="/admin/ops/accounts/"+str(customer)
    a=await client.post(path+"/block",json={"reason":"Demo review"}); assert a.status_code==409
    assert (await client.post("/admin/ops/orders/"+str(order)+"/cancel",json={"reason":"Demo cancellation"})).status_code==200
    a=await client.post(path+"/block",json={"reason":"Demo review"}); assert a.status_code==200,a.text
    a=await client.post(path+"/unblock",json={"reason":"Demo review completed"}); assert a.status_code==200,a.text
    assert (await get_db().users.find_one({"_id":customer}))["status"]=="active"

async def test_operations_require_admin(client):
    assert (await client.post("/admin/ops/wallet-adjust",json={})).status_code==401
    user=await sign_up_customer(client)
    assert (await client.post("/admin/ops/accounts/"+user.json()["data"]["user"]["id"]+"/block",json={"reason":"No"})).status_code==403

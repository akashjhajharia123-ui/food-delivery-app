import asyncio
import secrets
from datetime import datetime, timezone

import pytest
from bson import ObjectId
from app.core.security import create_token
from app.db.mongo import get_db
from app.db.seed import PICKUP
from app.routers import new_doc

pytestmark = pytest.mark.anyio
GPS = {"latitude": 19.12, "longitude": 72.92}


async def account(status="active", cash=0, role="partner"):
    u = {"_id": ObjectId(), "name": "Test rider", "email": secrets.token_hex(6)+"@example.com",
         "role": role, "password_hash": "disabled", "status": status, "token_version": 0,
         "partner": {"online": False, "cash_in_hand_paise": cash}}
    await get_db().users.insert_one(new_doc(**u))
    return {"cookie": "access_token="+create_token(u)}


async def ready(cash=0):
    order = {"order_no": secrets.token_hex(5), "customer_id": ObjectId(), "partner_id": None,
             "status": "ready", "pickup_address": PICKUP, "address": {**PICKUP, "line": "SECRET"},
             "instructions": "SECRET", "payment": {"method": "cod" if cash else "wallet",
             "wallet_used_paise": 0, "to_collect_paise": cash},
             "items": [{"qty": 2, "menu_item_id": ObjectId(), "name": "Meal", "price_paise": 100,
                        "line_total_paise": 200, "meals": [{"name":"Meal","restaurant_name":"Kitchen"}]}],
             "bill": {"items_paise": 200, "total_paise": 200},
             "status_history": [{"status": "ready", "at": datetime.now(timezone.utc)}]}
    return str((await get_db().orders.insert_one(new_doc(**order))).inserted_id)


async def online(client, headers):
    res = await client.patch("/partner/status", headers=headers, json={"online": True, "location": GPS})
    assert res.status_code == 200, res.text


async def test_access_and_location(client):
    for headers in [{}, await account("pending"), await account("blocked"), await account(role="customer")]:
        assert (await client.get("/partner/dashboard", headers=headers)).status_code in (401, 403)
    h = await account()
    for body in [{"online": "false"}, {"online": True}, {"online": True, "location": {**GPS, "latitude": 91}}]:
        assert (await client.patch("/partner/status", headers=h, json=body)).status_code == 422
    await online(client, h)
    assert (await client.get("/partner/dashboard", headers=h)).json()["data"]["online"]
    assert (await client.delete("/partner/location", headers=h)).json()["data"] == {"online": True, "sharing": False}
    assert (await client.get("/partner/orders/available", headers=h)).status_code == 409
    assert (await client.post(f"/partner/orders/{await ready()}/accept", headers=h)).status_code == 409


async def test_preview_privacy_and_cash_limit(client):
    h = await account(cash=180000)
    await online(client, h)
    allowed, denied, prepaid = await ready(20000), await ready(20001), await ready()
    r = await client.get("/partner/orders/available", headers=h)
    assert {o["id"] for o in r.json()["data"]} == {allowed, prepaid}
    assert all(k not in r.text for k in ("SECRET", "customer_id", "coordinates", "address"))
    assert (await client.post(f"/partner/orders/{denied}/accept", headers=h)).status_code == 409
    assert (await client.post(f"/partner/orders/{prepaid}/accept", headers=h)).status_code == 200


@pytest.mark.parametrize("same_partner", [False, True])
async def test_competing_claims(client, same_partner):
    a, b = await account(), await account()
    await online(client, a)
    await online(client, b)
    first = await ready()
    second = await ready() if same_partner else first
    results = await asyncio.gather(client.post(f"/partner/orders/{first}/accept", headers=a),
                                   client.post(f"/partner/orders/{second}/accept", headers=a if same_partner else b))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = a if same_partner or results[0].status_code == 200 else b
    await client.patch("/partner/status", headers=winner, json={"online": False})
    state = (await client.get("/partner/dashboard", headers=winner)).json()["data"]
    assert state["active"] and not state["online"]


async def test_release_only_before_pickup_by_owner(client):
    a, b = await account(), await account()
    await online(client, a)
    await online(client, b)
    key = await ready()
    url = f"/partner/orders/{key}"
    assert (await client.post(url+"/accept", headers=a)).status_code == 200
    reason = {"reason": "Tyre puncture"}
    assert (await client.post(url+"/release", headers=b, json=reason)).status_code == 409
    assert (await client.post(url+"/release", headers=a, json={"reason":"  "})).status_code == 422
    assert (await client.post(url+"/release", headers=a, json=reason)).status_code == 200
    assert await get_db().audit_logs.count_documents({"action":"partner.release", **reason}) == 1
    assert (await client.post(url+"/accept", headers=b)).status_code == 200
    await get_db().orders.update_one({"_id":ObjectId(key)}, {"$set":{"status":"picked_up"}})
    assert (await client.post(url+"/release", headers=b, json=reason)).status_code == 409

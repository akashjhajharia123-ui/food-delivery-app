import asyncio
import secrets

import pytest
from app.db.mongo import get_db
from tests.conftest import ADMIN

pytestmark = pytest.mark.anyio
BASE = "/partner/application"
PROFILE = {"phone":"9876543210", "date_of_birth":"2000-05-06", "vehicle_available":True}
PDF = ("my-sensitive-name.pdf", b"%PDF-1.4\nfictional sample\n%%EOF", "application/pdf")


async def start(client):
    creds = {"email":"applicant@example.com", "password":secrets.token_hex(12)}
    r = await client.post(BASE+"/start", json={**creds, "name":"Applicant"})
    assert r.status_code == 201, r.text
    assert r.json()["data"]["status"] == "pending"
    return creds


async def test_resume_and_role_isolation(client):
    creds = await start(client)
    assert (await client.post(BASE+"/start", json={**creds, "name":"Applicant"})).status_code == 409
    assert (await client.post(BASE+"/start", json={**creds, "name":"Demo", "role":"admin"})).status_code == 422
    token = client.cookies["application_token"]
    assert (await client.get("/partner/dashboard", headers={"Cookie":"access_token="+token})).status_code == 401
    assert (await client.get("/admin/users")).status_code == 401
    for bad in [{"phone":"1234"},{"vehicle_available":"false"},{"date_of_birth":"2025-02-29"},
                {"date_of_birth":"2099-12-31"},{"status":"active"}]:
        assert (await client.patch(BASE+"/profile",json={**PROFILE, **bad})).status_code == 422
    saved = await client.patch(BASE+"/profile",json={**PROFILE, "vehicle_available":False})
    assert saved.json()["data"]["phone"] == "+91"+PROFILE["phone"]
    client.cookies.clear()
    assert (await client.get(BASE+"/me")).status_code == 401
    r = await client.post(BASE+"/resume",json=creds)
    assert r.json()["data"] == saved.json()["data"]
    await get_db().users.update_one({"email":creds["email"]},{"$set":{"status":"rejected","partner.rejection_reason":"Unreadable"}})
    assert (await client.get(BASE+"/me")).json()["data"]["reason"] == "Unreadable"
    assert (await client.patch(BASE+"/profile",json=PROFILE)).status_code == 409
    await get_db().users.update_one({"email":creds["email"]},{"$set":{"status":"active"}})
    assert (await client.get(BASE+"/me")).status_code == 401
    assert (await client.get("/partner/dashboard", headers={"Cookie":"access_token="+token})).status_code == 401


async def test_private_documents(client):
    url = BASE+"/documents"
    assert (await client.post(url, files={"identity":PDF})).status_code == 401
    creds = await start(client)
    assert (await client.post(url,files={"identity":PDF})).status_code == 409
    await client.patch(BASE+"/profile",json=PROFILE)
    for raw, code in [(b"bad",415),(b"%PDF-"+b"x"*(5*1024*1024),413)]:
        r = await client.post(url,files={"identity":PDF,"licence":("bad.pdf",raw,"application/pdf")})
        assert r.status_code == code
    db = get_db()
    assert await db.files.count_documents({}) == 0
    responses = await asyncio.gather(*[client.post(url,files={"identity":PDF,"licence":PDF}) for _ in range(2)])
    assert sorted(r.status_code for r in responses) == [201,409]
    assert await db.files.count_documents({}) == await db["fs.files"].count_documents({}) == 2
    owner = await db.users.find_one({"email":creds["email"]})
    for key in owner["partner"]["documents_file_ids"]:
        record = await db.files.find_one({"_id":key})
        assert record["metadata"] == {"owner_id":owner["_id"], "private":True, "kind":"partner_document"}
        assert "sensitive" not in record["filename"]
    assert (await client.patch(BASE+"/profile",json=PROFILE)).status_code == 409
    assert (await client.get(f"/admin/media/files/{key}")).status_code == 401
    await client.post("/auth/login", json=ADMIN)
    assert (await client.get(f"/admin/media/files/{key}")).content == PDF[1]


async def test_wrong_password_limit(client):
    creds = await start(client)
    for _ in range(5):
        assert (await client.post(BASE+"/resume",json={**creds,"password":secrets.token_hex(12)})).status_code == 401
    assert (await client.post(BASE+"/resume",json=creds)).status_code == 423


async def test_day_one_account_resumes_without_creating_another_user(client):
    creds = {"email":"returning@example.com", "password":secrets.token_hex(12)}
    first = await client.post("/auth/register", json={**creds, "role":"partner", "name":"Returning Rider"})
    assert first.status_code == 201
    r = await client.post(BASE+"/resume",json=creds)
    assert r.status_code == 200 and r.json()["data"]["date_of_birth"] is None
    assert (await client.patch(BASE+"/profile", json=PROFILE)).status_code == 200
    db = get_db()
    assert await db.users.count_documents({"email":creds["email"]}) == 1
    saved = await db.users.find_one({"email":creds["email"]})
    assert saved["partner"]["date_of_birth"] == PROFILE["date_of_birth"]
    assert saved["partner"]["vehicle_available"] is True
    assert saved["status"] == "pending" and not saved["partner"]["online"]
    await db.users.update_one({"_id":saved["_id"]},{"$inc":{"token_version":1}})
    assert (await client.get(BASE+"/me")).status_code == 401

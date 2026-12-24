from uuid import uuid4

import pytest

from app.core.config import settings
from app.db.mongo import get_db

pytestmark = pytest.mark.anyio


async def test_browser_login(client, monkeypatch):
    headers = {"Host": "127.0.0.1:8001", "Origin": "http://127.0.0.1:3000"}

    async def inbox():
        return await client.get("/demo/inbox", headers=headers)

    assert (await inbox()).status_code == 404
    monkeypatch.setattr(settings, "demo_sms_enabled", True)
    assert (await client.get("/demo/inbox")).status_code == 404
    assert (await inbox()).json()["data"] == []
    assert (await client.get("/auth/customer-session")).json()["data"]["user"] is None
    assert (await client.patch("/customer/profile", json={"name": "Test"})).status_code == 401
    sent = await client.post("/auth/otp/request", headers={**headers, "Idempotency-Key": str(uuid4())},
                             json={"phone": "9876543210", "device_id": str(uuid4())})
    challenge = sent.json()["data"]["verification_id"]
    messages = await inbox()
    assert messages.headers["cache-control"] == "no-store"
    code = messages.json()["data"][0]["body"].split()[-1]
    assert (await client.get("/demo/inbox", headers={**headers, "Origin": "https://example.org"})).status_code == 404
    cookie = client.cookies.get("demo_sms")
    client.cookies.clear()
    assert (await inbox()).json()["data"] == []
    client.cookies.set("demo_sms", cookie + "x")
    assert (await inbox()).json()["data"] == []
    client.cookies.set("demo_sms", cookie)
    assert (await client.post("/auth/otp/verify", json={"verification_id": challenge, "code": code})).status_code == 200
    assert (await inbox()).json()["data"] == []
    assert (await client.patch("/customer/profile", json={"name": "  "})).status_code == 422
    assert (await client.patch("/customer/profile", json={"name": "Demo User"})).status_code == 200
    assert (await client.get("/auth/customer-session")).json()["data"]["user"]["name"] == "Demo User"
    assert (await get_db().users.find_one({"phone": "+919876543210"}))["name"] == "Demo User"

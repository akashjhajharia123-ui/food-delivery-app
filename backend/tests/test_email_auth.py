import secrets
from datetime import timedelta

import pytest

from app.core.config import settings
from app.core.demo import now_utc
from app.db.mongo import get_db

pytestmark = pytest.mark.anyio
HEADERS = {"Host": "127.0.0.1:8001", "Origin": "http://127.0.0.1:3000"}


async def inbox(client):
    return (await client.get("/demo/inbox", headers=HEADERS)).json()["data"]


async def test_email_journey(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_sms_enabled", True)
    account = dict(email="demo@example.com", password=secrets.token_hex(4))
    signup = dict(**account, name="Test", role="customer", accept_terms=True)
    result = await client.post("/auth/register", json=signup, headers=HEADERS)
    assert result.status_code == 201
    assert (await client.post("/auth/login", json=account)).status_code == 403
    token = (await inbox(client))[0]["link"]["token"]
    assert token not in result.text
    assert (await client.post("/auth/email/verify", json={"token": token})).status_code == 200
    assert (await client.post("/auth/email/verify", json={"token": token})).status_code == 400
    assert not await inbox(client)
    old = client.cookies.get("access_token")
    await client.post("/auth/register", json={**signup, "password": secrets.token_hex(8)}, headers=HEADERS)
    assert not await inbox(client)
    assert (await client.post("/auth/login", json=account)).status_code == 200
    links = []
    for _ in range(2):
        await client.post("/auth/password/forgot", json={"email": account["email"]}, headers=HEADERS)
        links.append((await inbox(client))[0]["link"]["token"])
    new = secrets.token_hex(10)
    for value, status in [(links[0], 400), (links[1], 200), (links[1], 400)]:
        response = await client.post("/auth/password/reset", json={"token": value, "password": new})
        assert response.status_code == status
    assert (await client.get("/auth/me")).status_code == 200
    client.cookies.clear()
    client.cookies.set("access_token", old)
    assert (await client.get("/auth/me")).status_code == 401
    client.cookies.clear()
    assert (await client.post("/auth/login", json=account)).status_code == 401
    assert (await client.post("/auth/login", json={**account, "password": new})).status_code == 200
    await client.post("/auth/password/forgot", json={"email": account["email"]}, headers=HEADERS)
    token = (await inbox(client))[0]["link"]["token"]
    await get_db().users.update_one({"email": account["email"]},
        {"$set": {"password_reset.expires_at": now_utc()-timedelta(seconds=1)}})
    assert (await client.post("/auth/password/reset", json={"token": token, "password": new})).status_code == 400


async def test_customer_inbox_restrictions(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_sms_enabled", True)
    for email in (settings.admin_email, "unknown@example.com"):
        response = await client.post("/auth/password/forgot", headers=HEADERS, json={"email": email})
        assert response.status_code == 200 and not await inbox(client)
    assert (await client.post("/auth/login", json={"email": settings.admin_email,
        "password": settings.admin_password, "customer_only": True})).status_code == 401
    details = dict(name="Riya", email="test@example.com", role="customer", password=secrets.token_hex(8))
    assert (await client.post("/auth/register", json=details)).status_code == 422
    assert (await client.post("/auth/register", json={**details, "accept_terms": True,
                                                       "password": "password"})).status_code == 422
    await client.post("/auth/register", json={**details, "accept_terms": True}, headers=HEADERS)
    assert await inbox(client)
    client.cookies.clear()
    assert not await inbox(client)

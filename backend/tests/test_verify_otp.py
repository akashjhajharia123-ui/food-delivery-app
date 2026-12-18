import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app import otp
from app.core.secure_fields import reveal_text
from app.db.mongo import get_db

pytestmark = pytest.mark.anyio
PHONE = "+918888888888"


def send(client):
    return client.post("/auth/otp/request", json={"phone": PHONE, "device_id": str(uuid4())},
                       headers={"Idempotency-Key": str(uuid4())})


async def challenge(client):
    response = await send(client)
    assert response.status_code == 200
    message = await get_db().fake_outbox.find_one({"to": PHONE}, sort=[("_id", -1)])
    return response.json()["data"]["verification_id"], reveal_text(message["body"]).split()[-1]


def verify(client, key, code):
    return client.post("/auth/otp/verify", json={"verification_id": key, "code": code})


async def test_sign_up_session_and_return(client, monkeypatch):
    now = otp.now_utc()
    monkeypatch.setattr(otp, "now_utc", lambda: now)
    monkeypatch.setattr(otp.secrets, "randbelow", lambda _: 42)
    key, code = await challenge(client)
    assert code == "000042"
    first = await verify(client, key, code)
    assert first.status_code == 200
    data = first.json()["data"]
    assert data["result"] == "created" and data["user"]["name"] is None
    assert "HttpOnly" in first.headers["set-cookie"] and "Max-Age=604800" in first.headers["set-cookie"]
    assert (await client.get("/auth/me")).json()["data"]["user"] == data["user"]
    assert (await client.post("/auth/logout")).status_code == 200
    assert (await client.get("/auth/me")).status_code == 401
    assert (await verify(client, key, code)).status_code == 410
    now += timedelta(seconds=31)
    again = await verify(client, *await challenge(client))
    assert again.json()["data"] == {"result": "signed_in", "user": data["user"]}
    assert await get_db().users.count_documents({"phone": PHONE}) == 1


async def test_concurrent_use(client):
    key, code = await challenge(client)
    results = await asyncio.gather(verify(client, key, code), verify(client, key, code))
    assert sorted(r.status_code for r in results) == [200, 410]
    assert await get_db().users.count_documents({"phone": PHONE}) == 1


async def test_expired_or_malformed(client, monkeypatch):
    key, code = await challenge(client)
    assert (await verify(client, "bad", code)).status_code == 422
    assert (await verify(client, key, 123456)).status_code == 422
    row = await get_db().otp_codes.find_one({"phone": PHONE})
    monkeypatch.setattr(otp, "now_utc", lambda: row["expires_at"])
    assert (await verify(client, key, code)).status_code == 410
    assert not await get_db().users.find_one({"phone": PHONE})


async def test_block_across_resend(client, monkeypatch):
    now = otp.now_utc()
    monkeypatch.setattr(otp, "now_utc", lambda: now)
    key, code = await challenge(client)
    wrong = str((int(code) + 1) % 1000000).zfill(6)
    for _ in range(4):
        assert (await verify(client, key, wrong)).status_code == 400
    now += timedelta(seconds=31)
    new, fresh = await challenge(client)
    assert (await verify(client, key, code)).status_code == 410
    wrong = str((int(fresh) + 1) % 1000000).zfill(6)
    assert (await verify(client, new, wrong)).json()["retry_after"] == 900
    now += timedelta(minutes=6)
    for response in [await verify(client, new, fresh), await send(client)]:
        assert response.status_code == 429 and response.json()["retry_after"] == 540
    now += timedelta(minutes=9)
    assert (await verify(client, new, fresh)).status_code == 410
    assert (await verify(client, *await challenge(client))).status_code == 200


@pytest.mark.parametrize("case", ["blocked", "deleted", "unverified", "partner", "admin"])
async def test_disallowed_accounts(client, case):
    db = get_db()
    now = otp.now_utc()
    role = case if case in ("partner", "admin") else "customer"
    await db.users.update_one({"role": role}, {"$set": {
        "role": role, "name": "Test", "email": "mobile-test@example.com", "password_hash": "unused",
        "phone": PHONE, "created_at": now, "updated_at": now,
        "status": "blocked" if case == "blocked" else "active",
        **({"deleted_at": now} if case == "deleted" else {}),
        **({"phone_verified_at": now} if case != "unverified" else {}),
    }}, upsert=True)
    result = await verify(client, *await challenge(client))
    assert result.status_code == 403 and "set-cookie" not in result.headers
    assert await db.users.count_documents({"phone": PHONE}) == 1

import asyncio
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from pymongo.errors import OperationFailure

from app import otp
from app.db.mongo import get_db
from app.core.secure_fields import reveal_text

pytestmark = pytest.mark.anyio
DEVICE = str(uuid4())


def send(client, phone="9876543210", device=DEVICE, key=None):
    return client.post("/auth/otp/request", json={"phone": phone, "device_id": device},
                       headers={"Idempotency-Key": key or str(uuid4())})


async def test_validation(client):
    for phone, device, error in [("5123456789", DEVICE, "INVALID_PHONE"),
                                 ("9876543210", None, "INVALID_DEVICE_ID")]:
        assert (await send(client, phone, device)).json()["error_code"] == error
    assert not await get_db().otp_codes.find_one({})


async def test_concurrent_retries(client):
    db = get_db()
    before = await db.users.count_documents({})
    key = str(uuid4())
    a, b = await asyncio.gather(send(client, key=key), send(client, "+91 98765 43210", key=key))
    assert a.status_code == 200 and a.json() == b.json()
    assert (await send(client, "8888888888", key=key)).status_code == 409
    assert await db.users.count_documents({}) == before
    assert await db.fake_outbox.count_documents({"subject": "Mobile login"}) == 1
    msg = await db.fake_outbox.find_one({"subject": "Mobile login"})
    code = reveal_text(msg["body"]).split()[-1]
    assert code.isdigit() and len(code) == 6
    assert code not in a.text and msg["delete_at"] - msg["created_at"] == otp.DAY
    row = await db.otp_codes.find_one({"phone": "+919876543210"})
    assert row["otp_hash"] == otp.digest("otp", a.json()["data"]["verification_id"], code)
    assert row["delete_at"] - row["created_at"] == timedelta(minutes=5)
    results = await asyncio.gather(send(client, "9123456789"), send(client, "9123456789"))
    assert sorted(r.status_code for r in results) == [200, 429]


async def test_limits_and_resends(client, monkeypatch):
    now = datetime.now(otp.timezone.utc).replace(tzinfo=None, microsecond=0)
    monkeypatch.setattr(otp, "now_utc", lambda: now)
    db = get_db()
    first = (await send(client)).json()["data"]
    await db.otp_codes.update_one({}, {"$set": {"attempts": 3}})
    now += timedelta(seconds=10)
    assert (await send(client)).json()["retry_after"] == 20
    now += timedelta(seconds=20)
    second = (await send(client)).json()["data"]
    assert second["verification_id"] != first["verification_id"]
    assert (await db.otp_codes.find_one({}))["attempts"] == 3
    for _ in range(3):
        now += timedelta(seconds=30)
        assert (await send(client)).status_code == 200
    assert (await send(client)).json()["retry_after"] == 3480
    now += timedelta(seconds=3480)
    assert (await send(client)).status_code == 200
    await db.otp_codes.update_one({}, {"$set": {"blocked_until": now + timedelta(minutes=15)}})
    assert (await send(client, device=str(uuid4()))).json()["retry_after"] == 900


async def test_delivery_failure(client, monkeypatch):
    def fail(_):
        raise OSError()
    monkeypatch.setattr(otp, "protect_text", fail)
    assert (await send(client)).json()["error_code"] == "OTP_DELIVERY_FAILED"
    assert (await send(client)).json()["retry_after"] == 10
    assert not await get_db().otp_codes.find_one({})


async def test_database_failure_rolls_back(client, monkeypatch):
    db = get_db()
    cls = type(db.fake_outbox)
    original = cls.insert_one

    async def fail(self, *args, **kwargs):
        if self.name == "fake_outbox":
            raise OperationFailure("test")
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(cls, "insert_one", fail)
    assert (await send(client)).status_code == 500
    assert not await db.otp_codes.find_one({})
    assert not await db.rate_limits.find_one({})


async def test_phone_and_ip_limits(client, monkeypatch):
    now = datetime.now(otp.timezone.utc).replace(tzinfo=None, microsecond=0)
    monkeypatch.setattr(otp, "now_utc", lambda: now)
    db = get_db()
    phone = "+919876543210"
    await db.users.insert_one(dict(phone=phone, phone_verified_at=now, role="customer",
                                  status="active", created_at=now, updated_at=now))
    existing = (await send(client)).json()
    new = (await send(client, "9123400000")).json()
    for response in (existing, new):
        assert response["data"].pop("verification_id")
    assert existing == new == otp.ok({"expires_in": 300, "resend_after": 30}, "OTP sent successfully")
    for scope, value, maximum, number in [
        ("phone", phone, 10, phone), ("ip", "127.0.0.1", 50, "9123400001")
    ]:
        result = await db.rate_limits.update_one({"_id": otp.digest(scope, value)},
            {"$set": {"sends": [now - timedelta(minutes=10)] * maximum}})
        assert result.matched_count
        response = await send(client, number, str(uuid4()))
        assert response.json()["error_code"] == "OTP_RATE_LIMITED"
        assert response.json()["retry_after"] == 3000

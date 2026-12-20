from datetime import datetime, timezone

import pytest
from pymongo.errors import DuplicateKeyError, WriteError

from app.db import indexes, mongo


@pytest.mark.anyio
async def test_mobile_accounts(client):
    users = mongo.get_db().users
    await users.create_index("email", unique=True)
    await indexes.setup()
    await indexes.setup()
    now = datetime.now(timezone.utc)
    base = dict(name="Riya", role="customer", status="active", created_at=now, updated_at=now)
    for number in ("+919000000001", "+919000000002"):
        await users.insert_one(dict(base, phone=number, phone_verified_at=now))
    with pytest.raises(DuplicateKeyError):
        await users.insert_one(dict(base, phone=number, phone_verified_at=now))
    for fields in (dict(phone="123"), dict(phone_verified_at=now),
                   dict(role="partner", phone="123", phone_verified_at=now)):
        with pytest.raises(WriteError) as error:
            await users.insert_one({**base, **fields})
        assert error.value.code == 121


@pytest.mark.anyio
async def test_verified_customer_can_resume_name_step(client):
    users = mongo.get_db().users
    now = datetime.now(timezone.utc)
    phone = "+919000000003"
    record = dict(role="customer", status="active", phone=phone,
                  phone_verified_at=now, created_at=now, updated_at=now)
    for invalid in (dict(record, phone_verified_at=None),
                    dict(record, email="test@example.com", password_hash="placeholder")):
        with pytest.raises(WriteError) as error:
            await users.insert_one(invalid)
        assert error.value.code == 121
    created = await users.insert_one(record)
    saved = await users.find_one({"phone": phone})
    assert saved["_id"] == created.inserted_id and "name" not in saved
    result = await users.update_one(
        {"_id": saved["_id"], "status": "active"},
        {"$set": {"name": "Rahul"}},
    )
    assert result.modified_count == 1
    assert await users.count_documents({"phone": phone}) == 1


@pytest.mark.anyio
async def test_name_required_before_order():
    from fastapi import HTTPException
    from app.customer_app import place_order

    with pytest.raises(HTTPException) as error:
        await place_order(None, user={"role": "customer", "status": "active"}, idempotency_key=None)
    assert error.value.status_code == 422
    assert "name" in error.value.detail

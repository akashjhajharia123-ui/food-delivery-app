import secrets

import pytest

from app.db.mongo import get_db


@pytest.mark.anyio
async def test_partner_can_register_before_submitting_vehicle(client):
    credentials = {"email": "rider@example.com", "password": secrets.token_hex(12)}
    payload = {**credentials, "role": "partner", "name": "Demo Rider"}
    result = await client.post("/auth/register", json=payload)
    assert result.status_code == 201, result.text
    user = result.json()["data"]["user"]
    assert user["status"] == "pending"
    assert user["partner"]["online"] is False
    saved = await get_db().users.find_one({"email": credentials["email"]})
    assert "vehicle" not in saved["partner"]
    assert (await client.post("/auth/register", json=payload)).status_code == 409
    assert (await client.get("/partner/orders/available")).status_code == 401

"""Test setup: every test run uses a separate database, food_delivery_test, never your normal data."""
import os
import secrets

os.environ["OTP_SECRET"] = secrets.token_hex(32)

os.environ.setdefault("MONGO_URL", os.environ.get("TEST_MONGO_URL", "mongodb://127.0.0.1:27017/?directConnection=true"))
os.environ["DB_NAME"] = "food_delivery_test"
# Individual timeout tests use explicit sweeps so the background task cannot race fixture setup.
os.environ["ORDER_TIMEOUT_WORKER_ENABLED"] = "false"
os.environ["JWT_SECRET"] = "test-only-secret-not-used-anywhere-else-0123456789"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "test-admin-password-123"

import httpx
import pytest
from asgi_lifespan import LifespanManager

from app.db import indexes, mongo, seed
from app.main import app

ADMIN = {"email": "admin@example.com", "password": "test-admin-password-123"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with LifespanManager(app):
        await mongo.client.drop_database("food_delivery_test")
        await indexes.setup()
        await seed.seed()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as http:
            yield http


async def sign_up_customer(client, email="riya@example.com", password="riya-password-123"):
    await client.post("/auth/register", json={"accept_terms": True, "name": "Riya", "email": email, "password": password, "role": "customer"})
    from app.core.secure_fields import reveal_text
    msg = await mongo.get_db().fake_outbox.find_one({"to": email, "action": "verify"})
    assert (await client.post("/auth/email/verify", json={"token": reveal_text(msg["body"])})).status_code == 200
    await client.post("/auth/logout")
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response

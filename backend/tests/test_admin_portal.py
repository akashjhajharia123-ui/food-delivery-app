"""Run against the existing isolated food_delivery_test fixture, not live data."""
import pytest
from tests.conftest import ADMIN, sign_up_customer

pytestmark = pytest.mark.anyio

async def test_portal_permissions(client):
    assert (await client.get("/admin/portal/overview")).status_code == 401
    await sign_up_customer(client)
    assert (await client.get("/admin/portal/catalog")).status_code == 403

async def test_dashboard_seed_counts(client):
    assert (await client.post("/auth/login", json=ADMIN)).status_code == 200
    result = await client.get("/admin/portal/overview")
    assert result.status_code == 200
    counts = result.json()["data"]["counts"]
    assert counts["meals"] == 10 and counts["sold_out"] == 1

async def test_catalog_and_meals(client):
    await client.post("/auth/login",json=ADMIN)
    result = await client.post("/admin/portal/catalog/categories",json={"name":"Admin test category","hidden":False,"order":8})
    assert result.status_code == 200, result.text
    category = result.json()["data"]["_id"]
    assert (await client.patch("/admin/portal/catalog/categories/"+category,json={"name":"Updated category","order":8,"hidden":True})).status_code == 200
    cuisines = (await client.get("/admin/portal/catalog")).json()["data"]["cuisines"]
    payload={"name":"Admin test dish","restaurant_name":"Demo","price_paise":9500,"category_ids":[category],"cuisine_id":cuisines[0]["_id"],"food_type":"veg"}
    meal = await client.post("/admin/portal/meals", json=payload)
    assert meal.status_code == 200, meal.text
    dish = meal.json()["data"]["_id"]
    updated = await client.patch("/admin/portal/meals/"+dish,json={**payload,"in_stock":False})
    assert updated.status_code == 200
    assert updated.json()["data"]["in_stock"] is False
    assert (await client.post("/admin/portal/meals",json={**payload,"price_paise":0})).status_code == 422
    assert (await client.post("/admin/portal/meals",json={**payload,"category_ids":["000000000000000000000000"]})).status_code == 422

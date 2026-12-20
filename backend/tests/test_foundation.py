"""Step 1 checks: the server starts, replies have one shape, guests can browse, old features are gone."""
import pytest

from app.db import indexes, mongo, seed
from app.main import app
from tests.conftest import ADMIN, sign_up_customer

pytestmark = pytest.mark.anyio


async def test_health_uses_standard_success_shape(client):
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True and body["data"]["ok"] is True and "message" in body


async def test_unknown_route_uses_standard_error_shape(client):
    response = await client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.json() == {"success": False, "error_code": "NOT_FOUND", "message": "Not Found"}


async def test_validation_error_lists_fields_without_internal_details(client):
    response = await client.post("/auth/login", json={"email": "not-an-email"})
    body = response.json()
    assert response.status_code == 422 and body["error_code"] == "VALIDATION_ERROR"
    assert {d["field"] for d in body["details"]} >= {"email", "password"}


async def test_guest_can_browse_home_meals_and_search_without_signing_in(client):
    home = (await client.get("/customer/home")).json()
    assert home["success"] and len(home["data"]["categories"]) == 6
    assert "deals" not in home["data"]
    assert all(item["in_stock"] for item in home["data"]["items"])
    meals = await client.get("/customer/meals")
    assert meals.status_code == 200 and len(meals.json()["data"]) >= 9


async def test_search_lists_available_meals_first_and_saves_nothing(client):
    results = (await client.get("/customer/search", params={"q": "ja"})).json()["data"]["items"]
    assert [i["name"] for i in results] == ["Gulab Jamun (2 pcs)"] and results[0]["in_stock"] is False
    pizzas = (await client.get("/customer/search", params={"q": "pizza"})).json()["data"]["items"]
    assert {"Margherita Pizza", "Paneer Tikka Pizza"} <= {i["name"] for i in pizzas}
    short = await client.get("/customer/search", params={"q": "p"})
    assert short.status_code == 422
    assert await mongo.get_db().users.count_documents({"recent_searches.0": {"$exists": True}}) == 0


async def test_customer_pages_still_require_sign_in(client):
    response = await client.get("/customer/orders")
    assert response.status_code == 401 and response.json()["error_code"] == "UNAUTHENTICATED"


async def test_customer_cannot_open_admin_pages(client):
    await sign_up_customer(client)
    response = await client.get("/admin/orders")
    assert response.status_code == 403 and response.json()["error_code"] == "FORBIDDEN"


async def test_login_keeps_cookie_inside_wrapped_reply(client):
    response = await sign_up_customer(client)
    assert "access_token" in response.headers.get("set-cookie", "")
    body = response.json()
    assert body["success"] and body["data"]["user"]["role"] == "customer"
    assert "password_hash" not in body["data"]["user"]
    me = (await client.get("/auth/me")).json()
    assert me["data"]["user"]["email"] == "riya@example.com"


async def test_deal_and_coupon_features_are_removed(client):
    paths = set(app.openapi()["paths"])
    assert not any("deal" in path or "coupon" in path for path in paths)
    await client.post("/auth/login", json=ADMIN)
    response = await client.post("/admin/catalog/coupons", json={"code": "SAVE10"})
    assert response.status_code == 404


async def test_admin_can_set_pickup_address(client):
    await client.post("/auth/login", json=ADMIN)
    new_pickup = {"line": "New pickup, Andheri", "location": {"type": "Point", "coordinates": [72.84, 19.12]}}
    response = await client.patch("/admin/settings", json={"default_pickup_address": new_pickup})
    assert response.status_code == 200
    assert response.json()["data"]["default_pickup_address"]["line"] == "New pickup, Andheri"


async def test_setup_keeps_otp_codes_collection(client):
    db = mongo.get_db()
    import uuid
    response = await client.post("/auth/otp/request",
        json={"phone": "9800000000", "device_id": str(uuid.uuid4())},
        headers={"Idempotency-Key": str(uuid.uuid4())})
    assert response.status_code == 200
    await indexes.setup()
    assert await db.otp_codes.count_documents({}) == 1


async def test_seed_can_run_twice_without_copies(client):
    db = mongo.get_db()
    before = await db.menu_items.count_documents({})
    await seed.seed()
    assert await db.menu_items.count_documents({}) == before == 10
    assert await db.users.count_documents({"role": "admin"}) == 1


async def test_meal_details_returns_one_meal_and_rejects_bad_ids(client):
    meals = (await client.get("/customer/meals")).json()["data"]
    meal = (await client.get(f"/customer/meals/{meals[0]['_id']}")).json()
    assert meal["success"] and meal["data"]["name"] == meals[0]["name"]
    assert (await client.get("/customer/meals/not-an-id")).status_code == 422
    assert (await client.get("/customer/meals/" + "0" * 24)).status_code == 404
    combo = next(m for m in meals if m.get("item_type") == "combo")
    details = (await client.get(f"/customer/meals/{combo['_id']}")).json()["data"]
    assert len(details["combo_meals"]) == len(combo["item_ids"])

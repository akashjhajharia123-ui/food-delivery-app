"""Create a disposable partner and a prepaid order in an empty local test DB."""
import asyncio
import os
from urllib.parse import urlsplit

from app.core.config import settings
from app.core.security import hash_password
from app.db import mongo, indexes, seed
from app.routers import new_doc
from tests.test_partner_availability import ready


async def setup():
    if settings.db_name != "bitezy_partner_browser_test" or urlsplit(settings.mongo_url).hostname != "127.0.0.1":
        raise RuntimeError("Use a disposable loopback MongoDB instance and bitezy_partner_browser_test.")
    await mongo.connect()
    try:
        if await mongo.db.list_collection_names():
            raise RuntimeError("The browser fixture requires an empty database.")
        await indexes.setup()
        await seed.seed()
        await mongo.db.users.insert_one(new_doc(
            name="Sam Rider", email=os.environ["PARTNER_TEST_EMAIL"],
            password_hash=hash_password(os.environ["PARTNER_TEST_PASSWORD"]),
            role="partner", status="active", token_version=0, partner={"online":False}))
        await ready()
    finally:
        await mongo.close()


if __name__ == "__main__":
    asyncio.run(setup())

from pymongo import AsyncMongoClient

from app.core.config import settings

client: AsyncMongoClient | None = None
db = None


async def connect() -> None:
    global client, db
    client = AsyncMongoClient(settings.mongo_url, serverSelectionTimeoutMS=5000)
    await client.admin.command("ping")
    db = client[settings.db_name]


async def close() -> None:
    if client is not None:
        await client.close()


def get_db():
    if db is None:
        raise RuntimeError("MongoDB has not connected")
    return db

"""MongoDB helpers for users, generated links, and batches."""
from datetime import datetime, timezone

from motor.motor_asyncio import AsyncIOMotorClient

from config import DB_NAME, MONGO_URI

mongo_client = None
database = None
users_collection = None
links_collection = None
batch_messages_collection = None


async def connect_db():
    """Connect to MongoDB and create the indexes used by the bot."""
    global mongo_client, database, users_collection
    global links_collection, batch_messages_collection

    if not MONGO_URI:
        raise RuntimeError("MONGO_URI is not configured.")

    mongo_client = AsyncIOMotorClient(MONGO_URI)
    database = mongo_client[DB_NAME]
    users_collection = database["users"]
    links_collection = database["links"]
    batch_messages_collection = database["batch_messages"]

    await mongo_client.admin.command("ping")
    await users_collection.create_index("user_id", unique=True)
    await links_collection.create_index("token1", unique=True)
    await links_collection.create_index("token2", unique=True)
    await links_collection.create_index([("user_id", 1), ("created_at", -1)])
    await batch_messages_collection.create_index(
        [("batch_id", 1), ("message_id", 1)], unique=True
    )
    await batch_messages_collection.create_index(
        [("channel_id", 1), ("message_id", 1)]
    )
    return database


def _require_collection(collection, name):
    if collection is None:
        raise RuntimeError(f"Database is not connected. Call connect_db() before using {name}.")


async def add_user(user):
    """Insert a new user once, or refresh profile details for an existing user."""
    _require_collection(users_collection, "users")
    now = datetime.now(timezone.utc)
    result = await users_collection.update_one(
        {"user_id": user.id},
        {
            "$set": {
                "first_name": user.first_name or "",
                "last_name": user.last_name or "",
                "username": user.username,
                "last_seen": now,
            },
            "$setOnInsert": {"user_id": user.id, "created_at": now},
        },
        upsert=True,
    )
    return result.upserted_id is not None


async def get_user(user_id: int):
    _require_collection(users_collection, "users")
    return await users_collection.find_one({"user_id": user_id})


async def save_link(document):
    _require_collection(links_collection, "links")
    result = await links_collection.insert_one(document)
    return result.inserted_id


async def get_link_by_token(token: str):
    """Find a saved share link by its public token2 value."""
    _require_collection(links_collection, "links")
    return await links_collection.find_one({"token2": token})


async def get_batch_messages(batch_id):
    """Return batch messages in their original ascending channel order."""
    _require_collection(batch_messages_collection, "batch_messages")
    cursor = batch_messages_collection.find({"batch_id": batch_id}).sort("message_id", 1)
    async for document in cursor:
        yield document


async def save_batch_messages(documents, batch_size=500):
    _require_collection(batch_messages_collection, "batch_messages")
    inserted = 0
    for offset in range(0, len(documents), batch_size):
        chunk = documents[offset:offset + batch_size]
        if chunk:
            result = await batch_messages_collection.insert_many(chunk, ordered=False)
            inserted += len(result.inserted_ids)
    return inserted


async def close_db():
    global mongo_client, database, users_collection
    global links_collection, batch_messages_collection

    if mongo_client is not None:
        mongo_client.close()

    mongo_client = None
    database = None
    users_collection = None
    links_collection = None
    batch_messages_collection = None

"""MongoDB helpers for user records."""
from datetime import datetime, timezone

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

from config import DB_NAME, MONGO_URI

mongo_client = None
database = None
users_collection = None


async def connect_db():
    """Connect to MongoDB and ensure user_id is unique."""
    global mongo_client, database, users_collection

    if not MONGO_URI:
        raise RuntimeError("MONGO_URI is not configured.")

    mongo_client = AsyncIOMotorClient(MONGO_URI)
    database = mongo_client[DB_NAME]
    users_collection = database["users"]

    await mongo_client.admin.command("ping")
    await users_collection.create_index("user_id", unique=True)
    return database


async def add_user(user):
    """Insert a new user once, or refresh profile details for an existing user.

    Returns True if this call created the user, otherwise False.
    """
    if users_collection is None:
        raise RuntimeError("Database is not connected. Call connect_db() first.")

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
            "$setOnInsert": {
                "user_id": user.id,
                "created_at": now,
            },
        },
        upsert=True,
    )
    return result.upserted_id is not None


async def get_user(user_id: int):
    """Return a user document, or None when the user does not exist."""
    if users_collection is None:
        raise RuntimeError("Database is not connected. Call connect_db() first.")
    return await users_collection.find_one({"user_id": user_id})


async def close_db():
    """Close the MongoDB client cleanly."""
    global mongo_client, database, users_collection

    if mongo_client is not None:
        mongo_client.close()

    mongo_client = None
    database = None
    users_collection = None

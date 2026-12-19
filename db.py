"""MongoDB helpers for users, generated links, batches, and runtime settings."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from motor.motor_asyncio import AsyncIOMotorClient

from config import AUTO_DELETE, CUSTOM_CAPTION, DB_NAME, MONGO_URI

mongo_client = None
database = None
users_collection = None
links_collection = None
batch_messages_collection = None
settings_collection = None
verification_collection = None
link_verifications_collection = None


async def connect_db():
    global mongo_client, database, users_collection
    global links_collection, batch_messages_collection, settings_collection, verification_collection, link_verifications_collection
    if not MONGO_URI:
        raise RuntimeError("MONGO_URI is not configured.")
    mongo_client = AsyncIOMotorClient(MONGO_URI)
    database = mongo_client[DB_NAME]
    users_collection = database["users"]
    links_collection = database["links"]
    batch_messages_collection = database["batch_messages"]
    settings_collection = database["settings"]
    verification_collection = database["verification_tokens"]
    link_verifications_collection = database["link_verifications"]
    await database["scheduled_set_posts"].create_index([("status", 1), ("run_at", 1)])
    await database["channel_sets"].create_index("number", unique=True)
    await mongo_client.admin.command("ping")
    await users_collection.create_index("user_id", unique=True)
    await links_collection.create_index("token1", unique=True)
    await links_collection.create_index("token2", unique=True)
    await verification_collection.create_index("token", unique=True)
    await link_verifications_collection.create_index([("user_id", 1), ("link_token", 1)], unique=True)
    await verification_collection.create_index("created_at", expireAfterSeconds=2592000)
    await links_collection.create_index([("user_id", 1), ("created_at", -1)])
    await batch_messages_collection.create_index([("batch_id", 1), ("message_id", 1)], unique=True)
    await batch_messages_collection.create_index([("channel_id", 1), ("message_id", 1)])
    await settings_collection.update_one(
        {"_id": "global"},
        {"$setOnInsert": {"auto_delete": AUTO_DELETE, "custom_caption": CUSTOM_CAPTION, "force_sub": [], "public_bot": True}},
        upsert=True,
    )
    return database


def _require_collection(collection, name):
    if collection is None:
        raise RuntimeError(f"Database is not connected. Call connect_db() before using {name}.")


async def add_user(user):
    _require_collection(users_collection, "users")
    now = datetime.now(timezone.utc)
    result = await users_collection.update_one(
        {"user_id": user.id},
        {"$set": {"first_name": user.first_name or "", "last_name": user.last_name or "",
                  "username": user.username, "last_seen": now},
         "$setOnInsert": {"user_id": user.id, "created_at": now}},
        upsert=True,
    )
    return result.upserted_id is not None


async def get_user(user_id: int):
    _require_collection(users_collection, "users")
    return await users_collection.find_one({"user_id": user_id})


async def list_user_ids():
    _require_collection(users_collection, "users")
    cursor = users_collection.find({}, {"user_id": 1, "_id": 0})
    return [int(item["user_id"]) async for item in cursor if item.get("user_id") is not None]


async def add_requested_channel(user_id: int, channel_id: int):
    """Remember a user's submitted join request without requiring admin approval."""
    _require_collection(users_collection, "users")
    result = await users_collection.update_one(
        {"user_id": int(user_id)},
        {"$addToSet": {"requested_channels": int(channel_id)}},
    )
    return result.modified_count > 0


async def save_link(document):
    _require_collection(links_collection, "links")
    result = await links_collection.insert_one(document)
    return result.inserted_id


async def get_link_by_token(token: str):
    _require_collection(links_collection, "links")
    return await links_collection.find_one({"token2": token})


async def get_batch_messages(batch_id):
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


async def create_verification(token, user_id, content_token, created_at, min_time, max_time, verification_type="time", link_token=None):
    _require_collection(verification_collection, "verification tokens")
    await verification_collection.insert_one({"token": token, "user_id": int(user_id),
        "content_token": content_token, "created_at": created_at,
        "min_verify_time": int(min_time), "max_verify_time": int(max_time),
        "verification_type": verification_type, "link_token": link_token})


async def get_verification(token):
    _require_collection(verification_collection, "verification tokens")
    return await verification_collection.find_one({"token": token})


async def delete_verification(token):
    _require_collection(verification_collection, "verification tokens")
    await verification_collection.delete_one({"token": token})


async def mark_verified(user_id, verified_until):
    _require_collection(users_collection, "users")
    await users_collection.update_one({"user_id": int(user_id)},
        {"$set": {"verified_until": verified_until}})


async def is_link_verified(user_id: int, link_token: str):
    _require_collection(link_verifications_collection, "link verifications")
    return await link_verifications_collection.find_one({"user_id": int(user_id), "link_token": str(link_token)}) is not None


async def mark_link_verified(user_id: int, link_token: str):
    _require_collection(link_verifications_collection, "link verifications")
    await link_verifications_collection.update_one(
        {"user_id": int(user_id), "link_token": str(link_token)},
        {"$setOnInsert": {"user_id": int(user_id), "link_token": str(link_token), "verified_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


async def set_premium_until(user_id: int, premium_until):
    _require_collection(users_collection, "users")
    await users_collection.update_one({"user_id": int(user_id)}, {"$set": {"premium_until": premium_until}}, upsert=True)


async def is_premium(user_id: int):
    user = await get_user(int(user_id)) or {}
    expiry = user.get("premium_until")
    if not expiry:
        return False
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry > datetime.now(timezone.utc)


async def get_settings():
    _require_collection(settings_collection, "settings")
    return await settings_collection.find_one({"_id": "global"}) or {
        "_id": "global", "auto_delete": AUTO_DELETE, "custom_caption": CUSTOM_CAPTION, "force_sub": [], "public_bot": True, "token_verification": False, "verify_time": 86400,
        "min_verify_time": 5, "max_verify_time": 3600
    }


async def update_settings(values, array_filters=None):
    _require_collection(settings_collection, "settings")
    kwargs = {"array_filters": array_filters} if array_filters else {}
    await settings_collection.update_one({"_id": "global"}, {"$set": values}, upsert=True, **kwargs)
    return await get_settings()


async def get_f_shortners():
    """Return F-token shortners, migrating the previous single-shortner settings once."""
    settings = await get_settings()
    items = settings.get("f_shortners")
    if isinstance(items, list):
        return items
    legacy = {
        "domain": (settings.get("f_shortner") or {}).get("domain"),
        "api": (settings.get("f_shortner") or {}).get("api"),
        "tutorial_url": settings.get("f_tutorial_url"),
        "tutorial_enabled": bool(settings.get("f_tutorial_enabled", False)),
        "verification_msg": settings.get("link_verification_msg"),
    }
    items = [legacy] if any(legacy.values()) else []
    await update_settings({"f_shortners": items})
    return items


async def next_f_shortner(user_id: int, shortners):
    """Choose this user's next configured shortner; the cycle resets at midnight IST."""
    _require_collection(users_collection, "users")
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
    count = len(shortners or [])
    if not count:
        return None
    await users_collection.update_one({"user_id": int(user_id)},
        {"$setOnInsert": {"user_id": int(user_id)}}, upsert=True)
    while True:
        user = await users_collection.find_one({"user_id": int(user_id)},
            {"f_shortner_cursor": 1, "f_shortner_cycle_date": 1}) or {}
        old_date = user.get("f_shortner_cycle_date")
        old_cursor = int(user.get("f_shortner_cursor", 0) or 0)
        start = old_cursor % count if old_date == today else 0
        selected_index = None
        for offset in range(count):
            index = (start + offset) % count
            item = shortners[index] or {}
            if str(item.get("domain") or "").strip() and str(item.get("api") or "").strip():
                selected_index = index
                break
        query = {"user_id": int(user_id)}
        query["f_shortner_cycle_date"] = old_date if old_date is not None else {"$exists": False}
        query["f_shortner_cursor"] = old_cursor if "f_shortner_cursor" in user else {"$exists": False}
        next_cursor = ((selected_index + 1) % count) if selected_index is not None else 0
        result = await users_collection.update_one(query, {"$set": {
            "f_shortner_cycle_date": today, "f_shortner_cursor": next_cursor
        }})
        if result.matched_count:
            return (shortners[selected_index], selected_index) if selected_index is not None else None


async def list_force_sub():
    settings = await get_settings()
    return settings.get("force_sub", [])


async def add_force_sub(channel_id, title, mode, invite_link=None):
    _require_collection(settings_collection, "settings")
    existing = next(
        (item for item in await list_force_sub() if int(item.get("channel_id", 0)) == int(channel_id)),
        None,
    )
    channel_doc = {
        "channel_id": int(channel_id), "title": title, "mode": mode, "invite_link": invite_link
    }
    if existing and existing.get("custom_url"):
        channel_doc["custom_url"] = existing["custom_url"]
    await settings_collection.update_one(
        {"_id": "global"},
        {"$pull": {"force_sub": {"channel_id": int(channel_id)}}},
    )
    await settings_collection.update_one(
        {"_id": "global"},
        {"$addToSet": {"force_sub": channel_doc}},
        upsert=True,
    )


async def remove_force_sub(channel_id):
    _require_collection(settings_collection, "settings")
    await settings_collection.update_one({"_id": "global"}, {"$pull": {"force_sub": {"channel_id": int(channel_id)}}})


async def list_admins():
    _require_collection(users_collection, "users")
    cursor = users_collection.find({"role": "admin"}).sort("user_id", 1)
    return [item async for item in cursor]


async def add_admin(user_id):
    _require_collection(users_collection, "users")
    await users_collection.update_one({"user_id": int(user_id)}, {"$set": {"role": "admin"}})


async def remove_admin(user_id):
    _require_collection(users_collection, "users")
    await users_collection.update_one({"user_id": int(user_id)}, {"$unset": {"role": ""}})


async def close_db():
    global mongo_client, database, users_collection
    global links_collection, batch_messages_collection, settings_collection, verification_collection, link_verifications_collection
    if mongo_client is not None:
        mongo_client.close()
    mongo_client = None
    database = None
    users_collection = None
    links_collection = None
    batch_messages_collection = None
    settings_collection = None
    verification_collection = None
    link_verifications_collection = None

"""Owner/admin broadcast commands and user verification-time status."""
import asyncio
import logging
from datetime import datetime, timezone

from telethon import events

from config import OWNER_ID
from db import add_user, get_user, list_user_ids

logger = logging.getLogger(__name__)


def _small(value):
    table = str.maketrans(
        "abcdefghijklmnopqrstuvwxyz",
        "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ",
    )
    return str(value).lower().translate(table)


async def _is_admin(user_id):
    if int(user_id) == OWNER_ID:
        return True
    user = await get_user(user_id)
    return bool(user and user.get("role") == "admin")


async def _delete_after(client, chat_id, message_id, seconds):
    await asyncio.sleep(seconds)
    try:
        await client.delete_messages(chat_id, message_id)
    except Exception:
        logger.info("Broadcast auto-delete failed for chat %s message %s", chat_id, message_id)


def register(client):
    @client.on(events.NewMessage(pattern=r"^/(broadcast|pbroadcast|fbroadcast)(?:@\w+)?(?:\s+(\d+))?\s*$"))
    async def broadcast_handler(event):
        if not event.is_private:
            return await event.respond("ᴘʟᴇᴀsᴇ ᴜsᴇ ʙʀᴏᴀᴅᴄᴀsᴛ ᴄᴏᴍᴍᴀɴᴅs ɪɴ ᴛʜᴇ ʙᴏᴛ's ᴘʀɪᴠᴀᴛᴇ ᴄʜᴀᴛ.")
        sender = await event.get_sender()
        if not await _is_admin(sender.id):
            return await event.respond("ᴛʜɪs ᴄᴏᴍᴍᴀɴᴅ ɪs ᴀᴠᴀɪʟᴀʙʟᴇ ᴛᴏ ᴛʜᴇ ʙᴏᴛ ᴏᴡɴᴇʀ ᴀɴᴅ ᴀᴅᴍɪɴs ᴏɴʟʏ.")

        source = await event.get_reply_message()
        if source is None:
            return await event.respond("ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴍᴇssᴀɢᴇ ᴡɪᴛʜ /broadcast, /pbroadcast ᴏʀ /fbroadcast [seconds].")

        command = event.pattern_match.group(1).lower()
        raw_time = event.pattern_match.group(2)
        delete_after = int(raw_time) if raw_time is not None else 0
        if delete_after < 0 or delete_after > 604800:
            return await event.respond("ᴀᴜᴛᴏ-ᴅᴇʟᴇᴛᴇ ᴛɪᴍᴇ ᴍᴜsᴛ ʙᴇ ʙᴇᴛᴡᴇᴇɴ 1 ᴀɴᴅ 604800 sᴇᴄᴏɴᴅs.")
        if raw_time is not None and delete_after == 0:
            return await event.respond("ᴜsᴇ ᴀ ᴘᴏsɪᴛɪᴠᴇ ɴᴜᴍʙᴇʀ ᴏғ sᴇᴄᴏɴᴅs, ᴏʀ ᴏᴍɪᴛ ᴛʜᴇ ᴛɪᴍᴇ ᴛᴏ ᴅɪsᴀʙʟᴇ ᴀᴜᴛᴏ-ᴅᴇʟᴇᴛᴇ.")

        try:
            recipients = await list_user_ids()
        except Exception:
            logger.exception("Could not load broadcast recipients")
            return await event.respond("ᴄᴏᴜʟᴅ ɴᴏᴛ ʟᴏᴀᴅ ᴛʜᴇ ᴜsᴇʀ ʟɪsᴛ. ᴘʟᴇᴀsᴇ ᴛʀʏ ᴀɢᴀɪɴ ʟᴀᴛᴇʀ.")

        status = await event.respond("ʙʀᴏᴀᴅᴄᴀsᴛ sᴛᴀʀᴛᴇᴅ. ᴘʟᴇᴀsᴇ ᴡᴀɪᴛ...")
        sent = 0
        failed = 0
        pinned = 0
        pin_failed = 0

        for user_id in recipients:
            try:
                if command == "fbroadcast":
                    delivered = await client.forward_messages(user_id, source)
                    if isinstance(delivered, (list, tuple)):
                        delivered = delivered[0] if delivered else None
                else:
                    # Resending the Message object copies content/entities/inline markup without a forward header.
                    delivered = await client.send_message(user_id, source)

                if delivered is None:
                    failed += 1
                    continue
                sent += 1

                if command == "pbroadcast":
                    try:
                        await client.pin_message(user_id, delivered, notify=False)
                        pinned += 1
                    except Exception:
                        pin_failed += 1
                        logger.info("Could not pin broadcast message for user %s", user_id, exc_info=True)

                if delete_after > 0:
                    asyncio.create_task(_delete_after(client, user_id, delivered.id, delete_after))
            except Exception:
                failed += 1
                logger.info("Broadcast delivery failed for user %s", user_id, exc_info=True)
                await asyncio.sleep(0.05)

        summary = (
            f"ʙʀᴏᴀᴅᴄᴀsᴛ ᴄᴏᴍᴘʟᴇᴛᴇᴅ.\n"
            f"ᴅᴇʟɪᴠᴇʀᴇᴅ: {sent}\n"
            f"ғᴀɪʟᴇᴅ: {failed}"
        )
        if command == "pbroadcast":
            summary += f"\nᴘɪɴɴᴇᴅ: {pinned}\nᴘɪɴ ғᴀɪʟᴇᴅ: {pin_failed}"
        if delete_after:
            summary += f"\nᴍᴇssᴀɢᴇs ᴡɪʟʟ ʙᴇ ᴅᴇʟᴇᴛᴇᴅ ᴀғᴛᴇʀ {delete_after} sᴇᴄᴏɴᴅs."
        try:
            await status.edit(summary)
        except Exception:
            await event.respond(summary)

    @client.on(events.NewMessage(pattern=r"^/mypremium(?:@\w+)?\s*$"))
    async def mypremium_handler(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        await add_user(user)
        data = await get_user(user.id) or {}
        expiry = data.get("verified_until")
        now = datetime.now(timezone.utc)

        if isinstance(expiry, str):
            try:
                expiry = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
            except ValueError:
                expiry = None
        if expiry and expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)

        if not expiry or expiry <= now:
            return await event.respond(_small("You do not have an active verification period."))

        seconds = max(0, int((expiry - now).total_seconds()))
        days, remainder = divmod(seconds, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, _ = divmod(remainder, 60)
        parts = []
        if days:
            parts.append(f"{days} {_small('day' if days == 1 else 'days')}")
        if hours:
            parts.append(f"{hours} {_small('hour' if hours == 1 else 'hours')}")
        if minutes:
            parts.append(f"{minutes} {_small('minute' if minutes == 1 else 'minutes')}")
        if not parts:
            parts.append(f"{seconds} {_small('seconds')}")
        await event.respond(
            _small("Your verification is active.") + "\n" +
            _small("Remaining time") + ": " + " ".join(parts)
        )

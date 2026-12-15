"""Handle normal /start greetings and generated deep-link delivery."""
import asyncio
import base64
import logging

from telethon import Button, events, utils
from telethon.tl.types import PeerChannel

from config import PROTECT_CONTENT
from db import add_user, get_user, get_link_by_token, get_batch_messages, get_settings

logger = logging.getLogger(__name__)


def _human_size(value):
    if value is None:
        return ""
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return str(value)


def _caption(content, template):
    values = {
        "caption": content.get("caption") or "",
        "filename": content.get("file_name") or "",
        "file_size": _human_size(content.get("file_size")),
    }
    template = template or "{caption}"
    for key, value in values.items():
        template = template.replace("{" + key + "}", str(value))
    return template.strip() or None


def _buttons(items):
    if not items:
        return None
    row = []
    for item in items:
        label = item.get("name") or "Open"
        url = item.get("url")
        data = item.get("data")
        if url:
            row.append(Button.url(label, url))
        elif data:
            try:
                row.append(Button.inline(label, base64.b64decode(data)))
            except Exception:
                logger.warning("Skipping an invalid saved callback button")
    return [row] if row else None


async def _send_saved_message(client, chat_id, content, settings):
    kind = content.get("message_type", "text")
    buttons = _buttons(content.get("buttons"))
    common = {"noforwards": PROTECT_CONTENT}
    if kind == "text":
        text = content.get("text") or content.get("caption") or ""
        return await client.send_message(chat_id, text, buttons=buttons, link_preview=False, **common)
    file_id = content.get("file_id")
    if not file_id:
        raise ValueError("Saved media has no reusable Telegram file_id")
    media = utils.unpack_bot_file_id(file_id)
    return await client.send_file(
        chat_id, media, caption=_caption(content, settings.get("custom_caption", "{caption}")),
        buttons=buttons, **common,
    )


async def _delete_later(client, chat_id, message_ids, seconds):
    await asyncio.sleep(seconds)
    try:
        await client.delete_messages(chat_id, message_ids)
    except Exception:
        logger.exception("Auto-delete failed for chat %s", chat_id)


async def _check_force_sub(client, user_id):
    settings = await get_settings()
    user_data = await get_user(user_id) or {}
    requested_channels = {int(cid) for cid in user_data.get("requested_channels", [])}
    missing = []

    for channel in settings.get("force_sub", []):
        channel_id = int(channel["channel_id"])
        mode = channel.get("mode", "force_sub")
        # Both modes first accept users who are already channel members.
        # For Request-to-Join, a submitted (possibly pending) request is also enough.
        try:
            entity = await client.get_entity(PeerChannel(channel_id))
            await client.get_permissions(entity, user_id)
            continue
        except Exception:
            logger.info("User %s is not a member of force-sub channel %s", user_id, channel_id)

        if mode == "request_to_join" and channel_id in requested_channels:
            continue

        link = channel.get("invite_link")
        if not link:
            try:
                entity = await client.get_entity(PeerChannel(channel_id))
                username = getattr(entity, "username", None)
                if username:
                    link = "https://t.me/" + username
            except Exception:
                logger.warning("Could not resolve force-sub channel %s", channel_id)
        missing.append((channel, link))

    return missing


async def _deliver_link(event, client, token, settings):
    link = await get_link_by_token(token)
    if not link:
        await event.respond("❌ Ye link invalid hai ya available nahi hai.")
        return
    sent = []
    failures = 0
    if link.get("type") == "single":
        try:
            message = await _send_saved_message(client, event.chat_id, link.get("content") or {}, settings)
            sent.append(message.id)
        except Exception:
            logger.exception("Could not deliver single link token")
            await event.respond("❌ Saved message deliver nahi ho saka. File ID invalid ya unavailable ho sakti hai.")
            return
    elif link.get("type") == "batch":
        async for item in get_batch_messages(link["_id"]):
            try:
                message = await _send_saved_message(client, event.chat_id, item, settings)
                sent.append(message.id)
            except Exception:
                failures += 1
                logger.exception("Could not deliver batch message %s", item.get("message_id"))
        if not sent:
            await event.respond("❌ Batch mein koi message deliver nahi ho saka.")
            return
    else:
        await event.respond("❌ Is link ka type supported nahi hai.")
        return
    if failures:
        await event.respond(f"⚠️ {failures} batch message(s) deliver nahi ho sake.")
    auto_delete = int(settings.get("auto_delete", 0) or 0)
    if auto_delete > 0 and sent:
        notice = await event.respond(f"⏳ Ye messages {auto_delete} seconds ke baad automatically delete ho jayenge.")
        sent.append(notice.id)
        asyncio.create_task(_delete_later(client, event.chat_id, sent, auto_delete))


def register(client):
    @client.on(events.NewMessage(pattern=r"^/start(?:@\w+)?(?:\s+([A-Za-z0-9_-]+))?$"))
    async def start_handler(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        await add_user(user)
        token = event.pattern_match.group(1)
        if token == "fsub":
            token = None
        missing = await _check_force_sub(client, user.id)
        if missing:
            buttons = []
            row = []
            for channel, link in missing:
                if link:
                    title = channel.get("title") or "Channel"
                    row.append(Button.url("ᴊᴏɪɴ " + title[:22], link))
                    if len(row) == 2:
                        buttons.append(row)
                        row = []
            if row:
                buttons.append(row)

            bot = await client.get_me()
            start_link = "https://t.me/" + bot.username + "?start=" + (token or "fsub")
            buttons.append([Button.url("ᴊᴏɪɴᴇᴅ", start_link)])
            await event.respond(
                "🔒 ᴘʟᴇᴀsᴇ ᴊᴏɪɴ ᴏʀ sᴜʙᴍɪᴛ ᴀ ᴊᴏɪɴ ʀᴇǫᴜᴇsᴛ ғᴏʀ ᴛʜᴇ ᴄʜᴀɴɴᴇʟs ʙᴇʟᴏᴡ.\n"
                "ᴛʜᴇɴ ᴛᴀᴘ ᴊᴏɪɴᴇᴅ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ.",
                buttons=buttons,
            )
            return
        if token:
            await _deliver_link(event, client, token, await get_settings())
            return
        first_name = user.first_name or "there"
        await event.respond(
            f"👋 Hello {first_name}!\n\n"
            "Send /genlink as a reply to a message to create a share link, "
            "or use /batch to share a channel message range."
        )

"""Handler for creating a share-link record from a replied-to message."""
import base64
import secrets
from datetime import datetime, timezone

from telethon import events, utils

from config import is_command_user_allowed\nfrom db import save_link


def _message_type(message):
    if message.photo:
        return "photo"
    if message.video:
        return "video"
    if message.audio:
        return "audio"
    if message.voice:
        return "voice"
    if message.video_note:
        return "video_note"
    if message.sticker:
        return "sticker"
    if message.gif:
        return "gif"
    if message.document:
        return "document"
    return "text"


def _buttons(message):
    result = []
    for row in message.buttons or []:
        for button in row:
            data = getattr(button, "data", None)
            if isinstance(data, bytes):
                data = base64.b64encode(data).decode("ascii")
            result.append({
                "name": getattr(button, "text", "") or "",
                "data": data or getattr(button, "url", None),
                "url": getattr(button, "url", None),
            })
    return result


def register(client):
    """Register the /genlink command."""
    @client.on(events.NewMessage(pattern=r"^/genlink(?:@\w+)?(?:\s|$)"))
    async def genlink_handler(event):
        if not event.is_private:
            await event.respond("❌ Please use /genlink in the bot's private chat.")
            return

        sender = await event.get_sender()\n        if not is_command_user_allowed(sender.id):\n            await event.respond("❌ Ye command sirf bot owner use kar sakta hai.")\n            return\n\n        message = await event.get_reply_message()
        if message is None:
            await event.respond("⚠️ Kisi message par reply karke /genlink bhejo.")
            return

        sender = await event.get_sender()
        kind = _message_type(message)
        media_file = getattr(message, "file", None)
        file_id = None
        if message.media is not None:
            try:
                file_id = utils.pack_bot_file_id(message.photo or message.document)
            except (TypeError, ValueError):
                file_id = None

        content = {
            "message_type": kind,
            "text": message.raw_text if kind == "text" else None,
            "caption": message.message if kind != "text" else None,
            "file_id": file_id,
            "file_name": getattr(media_file, "name", None) if media_file else None,
            "file_size": getattr(media_file, "size", None) if media_file else None,
            "buttons": _buttons(message),
        }
        token1 = secrets.token_urlsafe(18)
        token2 = secrets.token_urlsafe(18)
        document = {
            "type": "single",
            "user_id": sender.id,
            "token1": token1,
            "token2": token2,
            "content": content,
            "created_at": datetime.now(timezone.utc),
        }

        try:
            await save_link(document)
            me = await client.get_me()
            if not me.username:
                await event.respond("❌ Bot username available nahi hai, deep link generate nahi ho saka.")
                return
            await event.respond(
                "Here is your link :\n\n"
                f"https://t.me/{me.username}?start={token2}"
            )
        except Exception:
            await event.respond("❌ Link save nahi ho paya. Please thodi der baad try karein.")
            raise

"""Telegram Mini App entry command."""
import json
import logging
import urllib.request

from telethon import events

from config import BOT_TOKEN, MINI_APP_URL
from Plugins.text import sc

logger = logging.getLogger(__name__)


def _send_miniapp_message(chat_id):
    payload = {
        "chat_id": int(chat_id),
        "text": sc("Open your account dashboard to view your premium and verification status."),
        "reply_markup": {
            "inline_keyboard": [[{
                "text": sc("Open Mini App"),
                "web_app": {"url": MINI_APP_URL},
            }]]
        },
        "disable_web_page_preview": True,
    }
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description") or "Telegram Bot API request failed")


def register(client):
    @client.on(events.NewMessage(pattern=r"(?i)^/verify(?:@\w+)?\s*$"))
    async def verify_miniapp_handler(event):
        if not event.is_private:
            return await event.respond(sc("Please open this command in the bot's private chat."))
        try:
            import asyncio
            await asyncio.to_thread(_send_miniapp_message, event.chat_id)
        except Exception:
            logger.exception("Could not send Mini App launch button")
            await event.respond(sc("The Mini App is temporarily unavailable. Please try again later."))

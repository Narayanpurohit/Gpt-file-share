"""Track submitted Telegram channel join requests for Request-to-Join Force Sub."""
import logging

from telethon import events, utils
from telethon.tl import types

from db import add_requested_channel, get_settings, get_user

logger = logging.getLogger(__name__)


def register(client):
    @client.on(events.Raw(types=types.UpdateBotChatInviteRequester))
    async def join_request_handler(update):
        try:
            channel_id, peer_type = utils.resolve_id(utils.get_peer_id(update.peer))
            if peer_type is not types.PeerChannel:
                return

            settings = await get_settings()
            configured = any(
                int(item.get("channel_id", 0)) == int(channel_id)
                and item.get("mode") == "request_to_join"
                for item in settings.get("force_sub", [])
            )
            if not configured:
                return

            user_id = int(update.user_id)
            if await get_user(user_id):
                await add_requested_channel(user_id, int(channel_id))
                logger.info(
                    "Recorded join request: user=%s channel=%s",
                    user_id,
                    channel_id,
                )
            else:
                logger.info(
                    "Join request received for unregistered user=%s channel=%s",
                    user_id,
                    channel_id,
                )
        except Exception:
            logger.exception("Failed to process channel join request")

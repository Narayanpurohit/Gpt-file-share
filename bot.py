"""Main entry point for the GPT File Share Telegram bot."""
import asyncio
import logging
from telethon import TelegramClient
from config import API_HASH, API_ID, BOT_TOKEN, validate_config
from db import close_db, connect_db
from Plugins.start import register as register_start
from Plugins.fsub import register as register_fsub
from Plugins.genlink import register as register_genlink
from Plugins.batch import register as register_batch
from Plugins.settings import register as register_settings
from Plugins.broadcast import register as register_broadcast
from Plugins.sets import register as register_sets
from Plugins.commands import refresh_command_menu
from Plugins.miniapp import register as register_miniapp

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger(__name__)

async def main():
    validate_config()
    await connect_db()
    client = TelegramClient("gpt_file_share_bot", API_ID, API_HASH)
    register_start(client)
    register_fsub(client)
    register_genlink(client)
    register_settings(client)
    register_batch(client)
    register_broadcast(client)
    register_sets(client)
    register_miniapp(client)
    try:
        await client.start(bot_token=BOT_TOKEN)
        me = await client.get_me()
        logger.info("Bot started as @%s", me.username or me.id)
        await refresh_command_menu(client)
        logger.info("Telegram command menu synchronized")
        await client.run_until_disconnected()
    finally:
        await client.disconnect()
        await close_db()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot stopped.")

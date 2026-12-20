"""Keep Telegram's command menu synchronized with the configured bot mode."""
from telethon.tl.functions.bots import SetBotCommandsRequest
from telethon.tl.types import BotCommand, BotCommandScopeDefault

from db import get_settings
from Plugins.text import sc


COMMANDS = [
    ("start", "Start the bot and open shared files", False),
    ("genlink", "Generate a share link", True),
    ("genfreelink", "Generate a free share link", True),
    ("genlink2", "Generate a link with file verification", True),
    ("batch", "Generate a batch share link", True),
    ("batch2", "Generate a batch link with file verification", True),
    ("settings", "Open bot settings", True),
    ("setchannels", "Manage channel sets", True),
    ("sent", "Send a post to a channel set", True),
    ("shedule", "Schedule a post to a channel set", True),
    ("broadcast", "Broadcast a message to users", True),
    ("pbroadcast", "Broadcast and pin a message", True),
    ("fbroadcast", "Forward a broadcast message", True),
    ("add_premium", "Grant premium access to a user", True),
    ("upgrade", "View premium plans", False),
    ("mypremium", "Check your verification status", False),
    ("verify", "Open your account status Mini App", False),
]


async def refresh_command_menu(client, public_bot=None):
    if public_bot is None:
        settings = await get_settings()
        public_bot = bool(settings.get("public_bot", True))
    commands = []
    for name, description, admin_only in COMMANDS:
        label = sc(description)
        if admin_only and not public_bot:
            label += " (admin only)"
        commands.append(BotCommand(command=name, description=label))
    await client(SetBotCommandsRequest(
        scope=BotCommandScopeDefault(),
        lang_code="",
        commands=commands,
    ))
    return len(commands)

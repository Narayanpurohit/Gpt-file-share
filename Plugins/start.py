"""Handler for the /start command."""
from telethon import events

from db import add_user


def register(client):
    """Register the /start command handler on the Telegram client."""

    @client.on(events.NewMessage(pattern=r"^/start(?:\s|$)"))
    async def start_handler(event):
        user = await event.get_sender()
        is_new_user = await add_user(user)

        first_name = user.first_name or "there"
        if is_new_user:
            message = (
                f"👋 Welcome to GPT File Share, {first_name}!\n\n"
                "I'm glad you're here. Send /start anytime to see this greeting."
            )
        else:
            message = (
                f"👋 Hello again, {first_name}!\n"
                "Welcome back to GPT File Share."
            )

        await event.respond(message)

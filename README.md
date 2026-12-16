# GPT File Share

A Telegram bot built with **Telethon** and **MongoDB**.

## Setup

1. Use Python 3.10 or newer.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env`.
4. Configure Telegram API credentials, bot token, MongoDB URI, and the optional settings below.
5. Start the bot:

   ```bash
   python bot.py
   ```

## Commands

- `/start`: sends the welcome message. Opening a generated deep link (for example, `/start TOKEN2`) delivers the saved content.
- `/genlink`: reply to a text or media message with this command. The bot stores the message and metadata, then sends a deep link that follows the configured token-verification setting.
- `/genfreelink`: works like `/genlink`, but its deep link skips token verification (Force Sub checks still apply).
- `/broadcast [seconds]`: owner/admin only. Reply to a message to copy it to all registered users without a forward header; optional seconds auto-delete the delivered copies. Inline buttons are preserved.
- `/pbroadcast [seconds]`: same as `/broadcast`, and pins each delivered copy in the recipient chat.
- `/fbroadcast [seconds]`: forwards the replied-to message with its forward header; optional seconds auto-delete the forwarded copies.
- `/mypremium`: shows the current user's remaining verification period.
- `/batch`: forward the first channel message or send its `t.me` message link, then do the same for the last message. The bot saves each accessible message in the inclusive ID range and sends a batch deep link. Use `/cancel` to stop the flow.

## Environment settings

| Variable | Default | Description |
|---|---|---|
| `CUSTOM_CAPTION` | `{caption}` | Caption template for delivered media. Supports `{caption}`, `{filename}`, and `{file_size}`. |
| `AUTO_DELETE` | `0` | Delete delivered messages after this many seconds; `0` disables auto-delete. |
| `OWNER_ID` | `0` | Numeric Telegram user ID of the bot owner. |
| `PROTECT_CONTENT` | `false` | Enable Telegram content protection on delivered messages. |

Public/private access mode is managed from `/settings` by the owner. In private mode, only the owner can use `/genlink`, `/genfreelink`, and `/batch`. Broadcast commands are always owner/admin-only.

When auto-delete is enabled, the bot sends an expiry notice after delivery and deletes the delivered messages and notice after the configured number of seconds.

## Channel access

The bot must be a member of the source public or private channel and must be able to read its history. Private links in the form `https://t.me/c/CHANNEL_ID/MESSAGE_ID` are supported when the bot already has access. Public links in the form `https://t.me/CHANNEL_USERNAME/MESSAGE_ID` are supported. If access is missing, the bot returns an error.

## MongoDB collections

- `users`: user profiles.
- `links`: single-message records and batch metadata. Both `token1` and `token2` have unique indexes.
- `batch_messages`: one document per message, keyed by `batch_id` and message ID.

**Keep your real `.env` file private. Never commit API credentials, bot tokens, MongoDB URIs, or Telethon session files.**

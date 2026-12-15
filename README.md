# GPT File Share

A Telegram bot built with **Telethon** and **MongoDB**.

## Setup

1. Use Python 3.10 or newer.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env`.
4. Fill in `API_ID`, `API_HASH`, `BOT_TOKEN`, `MONGO_URI`, and `DB_NAME` in `.env`.
5. Start the bot:

   ```bash
   python bot.py
   ```

## Commands

- `/start`: stores a first-time user in MongoDB and sends a welcome message.
- `/genlink`: reply to a text or media message with this command. The bot stores the message text or packed Telegram file ID, caption, file metadata, and inline button metadata in the `links` collection, then sends a deep link containing `token2`.
- `/batch`: starts a two-step flow. Forward the first channel message or send its `t.me` message link, then do the same for the last message. The bot saves each accessible message in that inclusive ID range to `batch_messages` and stores batch metadata and both tokens in `links`. Use `/cancel` to stop the flow.

### Channel access

The bot must be a member of the source public or private channel and must be able to read its history. Private links in the form `https://t.me/c/CHANNEL_ID/MESSAGE_ID` are supported when the bot already has access. Public links in the form `https://t.me/CHANNEL_USERNAME/MESSAGE_ID` are supported. If access is missing, the bot returns an error.

### MongoDB collections

- `users`: user profiles.
- `links`: single-message link records and batch metadata. Both `token1` and `token2` have unique indexes.
- `batch_messages`: one document per message, keyed by `batch_id` and message ID. Messages are inserted in chunks.

**Note:** Token resolution / what happens when a generated deep link is opened is intentionally not implemented yet; token use-cases will be added once specified.

**Keep your real `.env` file private. Never commit API credentials, bot tokens, MongoDB URIs, or Telethon session files.**

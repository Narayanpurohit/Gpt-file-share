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

## Current command

- `/start`: stores a first-time user in MongoDB and sends a welcome message. Returning users receive a greeting.

## Project structure

- `bot.py` — starts the Telegram bot and registers plugins.
- `config.py` — loads credentials and settings from environment variables / `.env`.
- `db.py` — MongoDB connection and user database helpers.
- `Plugins/start.py` — `/start` command handler.

**Keep your real `.env` file private. Never commit API credentials, bot tokens, MongoDB URIs, or Telethon session files.**

"""Handle normal /start greetings and generated deep-link delivery."""
import asyncio
import base64
import logging
import json
import secrets
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from telethon import Button, events, utils
from telethon.tl.types import PeerChannel

from config import PROTECT_CONTENT, OWNER_ID
from Plugins.text import sc
from db import (add_user, get_user, get_link_by_token, get_batch_messages, get_settings,
                create_verification, get_verification, delete_verification, mark_verified,
                is_link_verified, mark_link_verified, is_premium, set_premium_until,
                get_f_shortners, next_f_shortner)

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
    source_message = None
    log_chat_id = content.get("log_chat_id")
    log_message_id = content.get("log_message_id")
    if log_chat_id and log_message_id:
        source_message = await client.get_messages(int(log_chat_id), ids=int(log_message_id))
    elif content.get("channel_id") and content.get("message_id"):
        source_message = await client.get_messages(int(content["channel_id"]), ids=int(content["message_id"]))
    if source_message is None or source_message.media is None:
        raise ValueError("Saved media source message is missing or has no media")
    return await client.send_file(
        chat_id, source_message.media, caption=_caption(content, settings.get("custom_caption", "{caption}")),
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

        link = channel.get("custom_url") or channel.get("invite_link")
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
        await event.respond("❌ ᴛʜɪs ʟɪɴᴋ ɪs ɪɴᴠᴀʟɪᴅ ᴏʀ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.")
        return
    sent = []
    failures = 0
    if link.get("type") == "single":
        try:
            message = await _send_saved_message(client, event.chat_id, link.get("content") or {}, settings)
            sent.append(message.id)
        except Exception:
            logger.exception("Could not deliver single link token")
            await event.respond("❌ ᴛʜᴇ sᴀᴠᴇᴅ ᴍᴇssᴀɢᴇ ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴅᴇʟɪᴠᴇʀᴇᴅ. ᴛʜᴇ ғɪʟᴇ ᴍᴀʏ ʙᴇ ɪɴᴠᴀʟɪᴅ ᴏʀ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ.")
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
            await event.respond("❌ ɴᴏ ᴍᴇssᴀɢᴇs ᴄᴏᴜʟᴅ ʙᴇ ᴅᴇʟɪᴠᴇʀᴇᴅ ғʀᴏᴍ ᴛʜɪs ʙᴀᴛᴄʜ.")
            return
    else:
        await event.respond("❌ ᴛʜɪs ʟɪɴᴋ ᴛʏᴘᴇ ɪs ɴᴏᴛ sᴜᴘᴘᴏʀᴛᴇᴅ.")
        return
    if failures:
        await event.respond(f"⚠️ {failures} ʙᴀᴛᴄʜ ᴍᴇssᴀɢᴇ(s) ᴄᴏᴜʟᴅ ɴᴏᴛ ʙᴇ ᴅᴇʟɪᴠᴇʀᴇᴅ.")
    auto_delete = int(settings.get("auto_delete", 0) or 0)
    if auto_delete > 0 and sent:
        notice_text = settings.get("auto_delete_msg") or f"⏳ ᴛʜᴇsᴇ ᴍᴇssᴀɢᴇs ᴡɪʟʟ ʙᴇ ᴀᴜᴛᴏᴍᴀᴛɪᴄᴀʟʟʏ ᴅᴇʟᴇᴛᴇᴅ ᴀғᴛᴇʀ {auto_delete} sᴇᴄᴏɴᴅs."
        notice = await event.respond(notice_text.replace("{seconds}", str(auto_delete)), parse_mode="html")
        sent.append(notice.id)
        asyncio.create_task(_delete_later(client, event.chat_id, sent, auto_delete))



def _shorten_verification_url(shortner, destination):
    domain = str(shortner.get("domain", "")).strip().rstrip("/")
    if not domain.startswith(("https://", "http://")):
        domain = "https://" + domain
    parsed = urllib.parse.urlparse(domain)
    if not parsed.netloc or parsed.scheme not in ("http", "https"):
        raise ValueError("Invalid shortener domain")
    endpoint = domain + ("/api/" if not parsed.path or parsed.path == "/" else parsed.path.rstrip("/") + "/")
    query = urllib.parse.urlencode({"api": shortner["api"], "url": destination})
    request = urllib.request.Request(endpoint + "?" + query, headers={"User-Agent": "GPTFileShare/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read(65536).decode("utf-8", "replace").strip()
    try:
        payload = json.loads(raw)
        if str(payload.get("status", "success")).lower() != "success":
            errors = payload.get("errors") or [payload.get("message") or "Shortener API error"]
            raise ValueError("; ".join(map(str, errors)))
        result = payload.get("shortenedUrl") or payload.get("shortened_url") or payload.get("url")
    except json.JSONDecodeError:
        result = raw
    if not result or urllib.parse.urlparse(str(result)).scheme not in ("https", "http"):
        raise ValueError("Shortener returned an invalid URL")
    return str(result)


async def _verification_deeplink(event, client, verification_token):
    record = await get_verification(verification_token)
    if not record or int(record.get("user_id", 0)) != int(event.sender_id):
        await event.respond("❌ ᴛʜɪs ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ʟɪɴᴋ ɪs ɪɴᴠᴀʟɪᴅ ᴏʀ ʙᴇʟᴏɴɢs ᴛᴏ ᴀɴᴏᴛʜᴇʀ ᴜsᴇʀ.")
        return
    settings = await get_settings()
    if await is_premium(event.sender_id):
        await delete_verification(verification_token)
        bot = await client.get_me()
        retry_url = "https://t.me/{}?start={}".format(bot.username, record.get("content_token"))
        await event.respond(sc("Premium is active. Tap Try Again to continue."), buttons=[[Button.url("♻️ ᴛʀʏ ᴀɢᴀɪɴ", retry_url)]])
        return
    now = datetime.now(timezone.utc)
    created = record["created_at"]
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    elapsed = (now - created).total_seconds()
    minimum = max(0, int(record.get("min_verify_time", settings.get("min_verify_time", 5))))
    maximum = max(minimum + 1, int(record.get("max_verify_time", settings.get("max_verify_time", 3600))))
    if elapsed < minimum:
        await event.respond("⏳ ᴛʀʏ ɴᴏᴛ ᴛᴏ ʙʏᴘᴀss ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ. ᴘʟᴇᴀsᴇ ᴡᴀɪᴛ {} sᴇᴄᴏɴᴅs.".format(max(1, int(minimum - elapsed))))
        return
    if elapsed > maximum:
        await event.respond("⌛ ᴛʜɪs ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ʟɪɴᴋ ʜᴀs ᴇxᴘɪʀᴇᴅ. ᴏᴘᴇɴ ʏᴏᴜʀ ᴏʀɪɢɪɴᴀʟ sʜᴀʀᴇ ʟɪɴᴋ ᴛᴏ ɢᴇɴᴇʀᴀᴛᴇ ᴀ ɴᴇᴡ ᴏɴᴇ.")
        return
    verify_time = max(1, int(settings.get("verify_time", 86400)))
    if record.get("verification_type") == "link":
        await mark_link_verified(event.sender_id, record.get("link_token"))
    else:
        await mark_verified(event.sender_id, now + timedelta(seconds=verify_time))
    await delete_verification(verification_token)
    bot = await client.get_me()
    original = record.get("content_token")
    retry_url = "https://t.me/{}?start={}".format(bot.username, original)
    await event.respond("✅ ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ sᴜᴄᴄᴇssғᴜʟ. ɴᴏᴡ ᴛᴀᴘ ᴛʀʏ ᴀɢᴀɪɴ ᴛᴏ ᴄᴏɴᴛɪɴᴜᴇ.",
        buttons=[[Button.url("ᴛʀʏ ᴀɢᴀɪɴ", retry_url)]])


async def _send_verification_prompt(event, client, user_id, content_token, settings, link_verification=False):
    selected_shortner = None
    shortner = {}
    if link_verification:
        selected = await next_f_shortner(user_id, await get_f_shortners())
        if selected:
            shortner, shortner_index = selected
            selected_shortner = shortner
    else:
        shortner = settings.get("shortner") or {}
    if not shortner.get("domain") or not shortner.get("api"):
        await event.respond("⚠️ ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ɪs ᴛᴇᴍᴘᴏʀᴀʀɪʟʏ ᴜɴᴀᴠᴀɪʟᴀʙʟᴇ. ᴘʟᴇᴀsᴇ ᴄᴏɴᴛᴀᴄᴛ ᴛʜᴇ ʙᴏᴛ ᴀᴅᴍɪɴ.")
        return
    bot = await client.get_me()
    verification_token = secrets.token_urlsafe(18)
    long_url = "https://t.me/{}?start=verify_{}".format(bot.username, verification_token)
    try:
        short_url = await asyncio.to_thread(_shorten_verification_url, shortner, long_url)
    except Exception:
        logger.exception("Could not create verification short link")
        await event.respond("⚠️ ᴄᴏᴜʟᴅ ɴᴏᴛ ɢᴇɴᴇʀᴀᴛᴇ ᴀ ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ʟɪɴᴋ. ᴘʟᴇᴀsᴇ ᴛʀʏ ᴀɢᴀɪɴ ʟᴀᴛᴇʀ.")
        return
    minimum = settings.get("f_min_verify_time", 5) if link_verification else settings.get("min_verify_time", 5)
    maximum = settings.get("f_max_verify_time", 3600) if link_verification else settings.get("max_verify_time", 3600)
    await create_verification(verification_token, user_id, content_token, datetime.now(timezone.utc),
        minimum, maximum,
        verification_type="link" if link_verification else "time", link_token=content_token if link_verification else None)
    buttons = [[Button.url("ᴠᴇʀɪғʏ", short_url)]]
    if settings.get("premium_enabled", False):
        buttons[0].append(Button.inline("💸 ᴀᴅ ғʀᴇᴇ", b"adfree:upgrade"))
    tutorial_url = (selected_shortner.get("tutorial_url") if link_verification else settings.get("tutorial_url"))
    tutorial_enabled = bool(selected_shortner.get("tutorial_enabled", False)) if link_verification else bool(tutorial_url)
    if tutorial_enabled and tutorial_url:
        buttons[0].append(Button.url("ᴛᴜᴛᴏʀɪᴀʟ", tutorial_url))
    bot_link = "https://t.me/{}?start={}".format(bot.username, content_token)
    buttons.append([Button.url("♻️ ᴛʀʏ ᴀɢᴀɪɴ", bot_link)])
    message_key = "verification_msg"
    default_message = "🔐 ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ʀᴇǫᴜɪʀᴇᴅ. ᴄᴏᴍᴘʟᴇᴛᴇ ᴠᴇʀɪғɪᴄᴀᴛɪᴏɴ ᴛᴏ ᴀᴄᴄᴇss ᴛʜɪs ғɪʟᴇ."
    verification_message = selected_shortner.get(message_key) if link_verification and selected_shortner else settings.get("link_verification_msg" if link_verification else message_key)
    await event.respond(verification_message or default_message, buttons=buttons, parse_mode="html")


async def _send_upgrade(client, chat_id):
    settings = await get_settings()
    premium_text = settings.get("premium_text") or sc("Premium details are not configured yet.")
    buttons = None
    if settings.get("send_screenshot") and settings.get("screenshot_username"):
        username = str(settings["screenshot_username"]).lstrip("@")
        buttons = [[Button.url(sc("Send Screenshot"), "https://t.me/" + username)]]
    qr_chat = settings.get("qr_image_chat_id")
    qr_message = settings.get("qr_image_message_id")
    if qr_chat and qr_message:
        source = await client.get_messages(int(qr_chat), ids=int(qr_message))
        if source and source.media:
            return await client.send_file(chat_id, source.media, caption=premium_text,
                                          parse_mode="html", buttons=buttons)
    return await client.send_message(chat_id, premium_text, parse_mode="html", buttons=buttons,
                                     link_preview=False)


def register(client):
    @client.on(events.NewMessage(pattern=r"^/start(?:@\w+)?(?:\s+([A-Za-z0-9_-]+))?$"))
    async def start_handler(event):
        if not event.is_private:
            return
        loading_message = None
        start_settings = await get_settings()
        if start_settings.get("loading_sticker_enabled") and start_settings.get("loading_sticker_chat_id") and start_settings.get("loading_sticker_message_id"):
            try:
                saved_sticker = await client.get_messages(int(start_settings["loading_sticker_chat_id"]), ids=int(start_settings["loading_sticker_message_id"]))
                if saved_sticker and saved_sticker.media:
                    loading_message = await client.send_file(event.chat_id, saved_sticker.media)
            except Exception:
                logger.exception("Could not send configured loading sticker")
        try:
            user = await event.get_sender()
            await add_user(user)
            token = event.pattern_match.group(1)
            if token and token.startswith("verify_"):
                await _verification_deeplink(event, client, token[len("verify_"):])
                return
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
                settings = await get_settings()
                link_record = await get_link_by_token(token)
                premium_user = await is_premium(user.id)
                if link_record and link_record.get("link_verification") and not premium_user:
                    if not await is_link_verified(user.id, token):
                        await _send_verification_prompt(event, client, user.id, token, settings, link_verification=True)
                        return
                elif settings.get("token_verification", False) and not premium_user and not (link_record and link_record.get("skip_verification", False)):
                    user_data = await get_user(user.id) or {}
                    verified_until = user_data.get("verified_until")
                    now = datetime.now(timezone.utc)
                    if verified_until and verified_until.tzinfo is None:
                        verified_until = verified_until.replace(tzinfo=timezone.utc)
                    if not verified_until or verified_until <= now:
                        await _send_verification_prompt(event, client, user.id, token, settings)
                        return
                await _deliver_link(event, client, token, settings)
                return
            first_name = user.first_name or "there"
            await event.respond(
                f"👋 ʜᴇʟʟᴏ {first_name}!\n\n"
                "ʀᴇᴘʟʏ ᴛᴏ ᴀ ᴍᴇssᴀɢᴇ ᴡɪᴛʜ /genlink, /genfreelink, ᴏʀ /genlink2 ᴛᴏ ᴄʀᴇᴀᴛᴇ ᴀ sʜᴀʀᴇ ʟɪɴᴋ, "
                "ᴏʀ ᴜsᴇ /batch ᴏʀ /batch2 ᴛᴏ sʜᴀʀᴇ ᴀ ᴄʜᴀɴɴᴇʟ ᴍᴇssᴀɢᴇ ʀᴀɴɢᴇ."
            )
        finally:
            if loading_message:
                try:
                    await client.delete_messages(event.chat_id, loading_message.id)
                except Exception:
                    logger.exception("Could not delete loading sticker")


    @client.on(events.NewMessage(pattern=r"^/add_premium(?:@\w+)?(?:\s|$)"))
    async def add_premium_handler(event):
        if not event.is_private:
            return
        actor = await event.get_sender()
        actor_data = await get_user(actor.id) or {}
        if actor.id != OWNER_ID and actor_data.get("role") != "admin":
            return await event.respond(sc("Only the owner and admins can use this command."))
        parts = (event.raw_text or "").split()
        if len(parts) != 3 or not parts[1].isdigit():
            return await event.respond(sc("Usage:") + " /add_premium USER_ID TIME\n" + sc("Example:") + " /add_premium 123456789 30d")
        import re as _re
        match = _re.fullmatch(r"(\d+)([smhdw])", parts[2].lower())
        if not match or int(match.group(1)) < 1:
            return await event.respond(sc("Time must be like 30d, 12h, 60m, or 1w."))
        target_id = int(parts[1])
        unit_seconds = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
        now = datetime.now(timezone.utc)
        target_data = await get_user(target_id) or {}
        current = target_data.get("premium_until")
        if current and current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        base = current if current and current > now else now
        expiry = base + timedelta(seconds=int(match.group(1)) * unit_seconds[match.group(2)])
        await set_premium_until(target_id, expiry)
        await event.respond(sc("Premium activated for user {} until {} UTC.").format(target_id, expiry.strftime("%Y-%m-%d %H:%M")))

    @client.on(events.NewMessage(pattern=r"^/upgrade(?:@\w+)?(?:\s|$)"))
    async def upgrade_handler(event):
        if event.is_private:
            try:
                await _send_upgrade(client, event.chat_id)
            except Exception:
                logger.exception("Could not send premium upgrade details")
                await event.respond(sc("Could not load the upgrade details. Please try again later."))

    @client.on(events.CallbackQuery(pattern=rb"^adfree:upgrade$"))
    async def adfree_callback(event):
        try:
            await _send_upgrade(client, event.sender_id)
            await event.answer()
        except Exception:
            logger.exception("Could not send Ad Free upgrade details")
            await event.answer(sc("Could not load upgrade details. Please try again."), alert=True)

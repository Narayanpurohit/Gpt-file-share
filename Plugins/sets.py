"""Channel-set management, instant delivery and persistent scheduled posts."""
import asyncio
import logging
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

from telethon import Button, events
from telethon.tl.types import PeerChannel

import db
from Plugins.text import sc
from Plugins.settings import allowed

logger = logging.getLogger(__name__)
TZ = ZoneInfo("Asia/Kolkata")
SESSIONS = {}
_scheduler_task = None


def _sets():
    return db.database["channel_sets"]


def _jobs():
    return db.database["scheduled_set_posts"]


async def _get_set(number):
    return await _sets().find_one({"number": int(number)})


async def _list_sets():
    return [x async for x in _sets().find({}).sort("number", 1)]


async def _next_number():
    items = await _list_sets()
    used = {int(x["number"]) for x in items}
    n = 1
    while n in used:
        n += 1
    return n


async def _home(event, notice=None):
    items = await _list_sets()
    body = (sc("Set Channels") + "\n\n" + ("\n".join(f"{sc('Set')} {x['number']}" for x in items) or sc("No sets created yet.")))
    if notice:
        body = notice + "\n\n" + body
    buttons = [[Button.inline(sc(f"Set {x['number']}"), f"sets:detail:{x['number']}"), Button.inline(sc("X"), f"sets:delete:{x['number']}")] for x in items]
    buttons.append([Button.inline(sc("Create Set"), b"sets:create"), Button.inline(sc("Back"), b"st:home")])
    await event.edit(body, buttons=buttons)


async def _detail(event, number, notice=None):
    item = await _get_set(number)
    if not item:
        return await _home(event, sc("Set not found."))
    channels = item.get("channels", [])
    body = sc(f"Set {number}") + "\n\n" + sc("Channels") + ":\n" + ("\n".join(str(c) for c in channels) or sc("No channels added."))
    body += "\n\n" + sc("Button Name") + ": " + sc(item.get("button_name", "Download"))
    if notice:
        body = notice + "\n\n" + body
    await event.edit(body, buttons=[
        [Button.inline(sc("Add Channel"), f"sets:add:{number}"), Button.inline(sc("Delete Channel"), f"sets:remove:{number}")],
        [Button.inline(sc("Button Name"), f"sets:button:{number}")],
        [Button.inline(sc("Back"), b"sets:home")]])


def _has_uploadable_media(message):
    return bool(getattr(message, "photo", None) or getattr(message, "document", None))


def _prompt(session, event, step, **extra):
    SESSIONS[session] = {"step": step, "chat_id": event.chat_id, "message_id": getattr(event, "message_id", None) or getattr(event, "id", None), **extra}


async def _send_processed(client, source_chat, source_id, channel_ids, url, button_name, clean_text=None):
    source = await client.get_messages(source_chat, ids=source_id)
    if not source:
        raise ValueError("The source message is no longer available.")
    buttons = [[Button.url(button_name, url)]]
    if _has_uploadable_media(source):
        caption = clean_text if clean_text is not None else (source.raw_text or "")
        return await client.send_file(channel_ids, source.media, caption=caption or None, buttons=buttons)
    message_text = clean_text if clean_text is not None else (source.raw_text or "")
    return await client.send_message(channel_ids, message_text, buttons=buttons, link_preview=False)


async def _deliver_job(client, job):
    source = await client.get_messages(int(job["source_chat_id"]), ids=int(job["source_message_id"]))
    if not source:
        raise ValueError("Scheduled source message is unavailable.")
    text = job.get("clean_text", "")
    buttons = [[Button.url(sc(job.get("button_name") or "Download"), job["url"])]]
    delivered = 0
    failed = 0
    for channel_id in job.get("channel_ids", []):
        try:
            if _has_uploadable_media(source):
                await client.send_file(int(channel_id), source.media, caption=text or None, buttons=buttons)
            else:
                await client.send_message(int(channel_id), text, buttons=buttons, link_preview=False)
            delivered += 1
        except Exception:
            failed += 1
            logger.exception("Scheduled post failed for channel %s", channel_id)
        await asyncio.sleep(0.05)
    await _jobs().update_one({"_id": job["_id"]}, {"$set": {"status": "done", "delivered": delivered, "failed": failed, "completed_at": datetime.now(timezone.utc)}})


async def _scheduler(client):
    await _jobs().update_many({"status": "processing"}, {"$set": {"status": "pending"}})
    while True:
        now = datetime.now(timezone.utc)
        cursor = _jobs().find({"status": "pending", "run_at": {"$lte": now}}).sort("run_at", 1).limit(10)
        async for job in cursor:
            claim = await _jobs().update_one({"_id": job["_id"], "status": "pending"}, {"$set": {"status": "processing"}})
            if not claim.modified_count:
                continue
            try:
                await _deliver_job(client, job)
            except Exception as exc:
                logger.exception("Scheduled set post could not be delivered")
                await _jobs().update_one({"_id": job["_id"]}, {"$set": {"status": "failed", "error": str(exc)[:500]}})
        await asyncio.sleep(5)


def register(client):
    global _scheduler_task

    @client.on(events.NewMessage(pattern=r"^/setchannels(?:@\w+)?\s*$"))
    async def settings_command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond(sc("This command is available to the owner and registered admins only."))
        await event.respond(sc("Set Channels"), buttons=[[Button.inline(sc("Open Set Channels"), b"sets:home")]])

    @client.on(events.CallbackQuery(pattern=rb"^sets:"))
    async def callbacks(event):
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.answer(sc("Access denied."), alert=True)
        data = event.data.decode().split(":")
        action = data[1]
        if action == "home":
            SESSIONS.pop(user.id, None)
            await _home(event)
        elif action == "create":
            number = await _next_number()
            await _sets().insert_one({"number": number, "channels": [], "button_name": "Download", "created_at": datetime.now(timezone.utc)})
            await _detail(event, number, sc("Set created."))
        elif action == "delete":
            number = int(data[2])
            await event.edit(sc(f"Delete Set {number}? This only removes its database record. Telegram channels will not be changed and existing scheduled posts will continue."), buttons=[
                [Button.inline(sc("Yes Delete"), f"sets:confirmdelete:{number}"), Button.inline(sc("Cancel"), b"sets:home")]])
        elif action == "confirmdelete":
            number = int(data[2])
            await _sets().delete_one({"number": number})
            await _home(event, sc("Set deleted from the database. Existing scheduled posts were not cancelled."))
        elif action == "add":
            number = int(data[2])
            if not await _get_set(number):
                return await _home(event, sc("Set not found."))
            _prompt(user.id, event, "add_channel", set_number=number)
            await event.edit(sc("Send the channel ID or @username. The bot must be an administrator in that channel."), buttons=[[Button.inline(sc("Cancel"), b"sets:home")]])
        elif action == "remove":
            number = int(data[2])
            item = await _get_set(number)
            if not item:
                return await _home(event)
            channels = item.get("channels", [])
            buttons = [[Button.inline(str(cid), f"sets:confirmremove:{number}:{cid}")] for cid in channels]
            buttons.append([Button.inline(sc("Back"), f"sets:detail:{number}")])
            await event.edit(sc("Select a channel ID to remove from this set. The Telegram channel will not be affected."), buttons=buttons)
        elif action == "confirmremove":
            number, cid = int(data[2]), int(data[3])
            await _sets().update_one({"number": number}, {"$pull": {"channels": cid}})
            await _detail(event, number, sc("Channel ID removed from this set."))
        elif action == "detail":
            await _detail(event, int(data[2]))
        elif action == "button":
            number = int(data[2])
            _prompt(user.id, event, "button_name", set_number=number)
            await event.edit(sc("Send the new URL button name. Default: Download."), buttons=[[Button.inline(sc("Cancel"), f"sets:detail:{number}")]])

    @client.on(events.NewMessage(pattern=r"^/sent(?:@\w+)?\s+(\d+)\s*$"))
    async def sent_command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond(sc("This command is available to the owner and registered admins only."))
        number = int(event.pattern_match.group(1))
        item = await _get_set(number)
        if not item or not item.get("channels"):
            return await event.respond(sc("Set not found or no channels are configured."))
        _prompt(user.id, event, "sent_message", set_number=number)
        await event.respond(sc("Now send the message or media. Put the URL on the last line of its caption or text."))

    @client.on(events.NewMessage(pattern=re.compile(r"^/shedule(?:@\w+)?\s+(\d+)\s+(\d{1,2}/\d{1,2}/\d{2,4})\s+(\d{1,2}:\d{2})\s*(am|pm)\s*$", re.I)))
    async def schedule_command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond(sc("This command is available to the owner and registered admins only."))
        number = int(event.pattern_match.group(1))
        item = await _get_set(number)
        if not item or not item.get("channels"):
            return await event.respond(sc("Set not found or no channels are configured."))
        date_text, time_text, ampm = event.pattern_match.group(2, 3, 4)
        try:
            fmt = "%d/%m/%y %I:%M %p" if len(date_text.split("/")[-1]) == 2 else "%d/%m/%Y %I:%M %p"
            local_dt = datetime.strptime(f"{date_text} {time_text} {ampm.upper()}", fmt).replace(tzinfo=TZ)
            run_at = local_dt.astimezone(timezone.utc)
            if run_at <= datetime.now(timezone.utc):
                raise ValueError("Scheduled time must be in the future (IST).")
        except ValueError as exc:
            return await event.respond(sc(str(exc)) if "future" in str(exc) else sc("Invalid date or time. Use DD/MM/YY HH:MM AM/PM."))
        _prompt(user.id, event, "schedule_message", set_number=number, run_at=run_at, channel_ids=list(item["channels"]), button_name=item.get("button_name", "Download"))
        await event.respond(sc("Now send the message or media. Put the URL on the last line of its caption or text. The post will be scheduled in IST."))

    @client.on(events.NewMessage(incoming=True))
    async def input_handler(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        session = SESSIONS.get(user.id)
        if not session or not await allowed(user.id) or event.raw_text and event.raw_text.startswith("/"):
            return
        step = session["step"]
        try:
            if step == "add_channel":
                raw = (event.raw_text or "").strip()
                if not raw:
                    raise ValueError("Send a channel ID or @username.")
                if raw.lstrip("-").isdigit():
                    cid_raw = int(raw)
                    raw_id = int(str(abs(cid_raw))[3:]) if str(abs(cid_raw)).startswith("100") else abs(cid_raw)
                    entity = await client.get_entity(PeerChannel(raw_id))
                else:
                    entity = await client.get_entity(raw)
                me = await client.get_me()
                try:
                    perms = await client.get_permissions(entity, me)
                except Exception:
                    raise ValueError("The bot is not an administrator in this channel. Add the bot and grant admin access first, then try again.")
                if not getattr(perms, "is_admin", False):
                    raise ValueError("The bot is not an administrator in this channel. Grant admin access first, then try again.")
                cid = int(entity.id)
                result = await _sets().update_one({"number": session["set_number"]}, {"$addToSet": {"channels": cid}})
                if not result.matched_count:
                    raise ValueError("Set no longer exists.")
                SESSIONS.pop(user.id, None)
                from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
                await _detail(proxy, session["set_number"], sc("Channel ID added."))
            elif step == "button_name":
                value = (event.raw_text or "").strip()
                if not value or len(value) > 50:
                    raise ValueError("Button name must contain 1 to 50 characters.")
                await _sets().update_one({"number": session["set_number"]}, {"$set": {"button_name": value}})
                SESSIONS.pop(user.id, None)
                from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
                await _detail(proxy, session["set_number"], sc("Button name updated."))
            elif step in ("sent_message", "schedule_message"):
                message_text = event.raw_text or event.message.message or ""
                lines = message_text.rstrip().splitlines()
                if not lines:
                    raise ValueError("Message caption or text must end with a URL.")
                url = lines[-1].strip()
                parsed = urlparse(url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValueError("The last line must be a valid http(s) URL.")
                clean_text = "\n".join(lines[:-1]).rstrip()
                if not event.message.media and not clean_text:
                    raise ValueError("Add message text before the URL line.")
                number = session["set_number"]
                if step == "sent_message":
                    item = await _get_set(number)
                    if not item:
                        raise ValueError("Set no longer exists.")
                    status = await event.respond(sc("Sending message to the set channels..."))
                    sent = failed = 0
                    for cid in item.get("channels", []):
                        try:
                            if _has_uploadable_media(event.message):
                                await client.send_file(cid, event.message.media, caption=clean_text or None, buttons=[[Button.url(sc(item.get("button_name", "Download")), url)]])
                            else:
                                await client.send_message(cid, clean_text, buttons=[[Button.url(sc(item.get("button_name", "Download")), url)]], link_preview=False)
                            sent += 1
                        except Exception:
                            failed += 1
                            logger.exception("Set delivery failed for channel %s", cid)
                    await status.edit(sc(f"Delivery completed. Sent: {sent}. Failed: {failed}."))
                else:
                    await _jobs().insert_one({
                        "set_number": number, "channel_ids": session["channel_ids"],
                        "source_chat_id": int(event.chat_id), "source_message_id": int(event.message.id),
                        "clean_text": clean_text, "url": url, "button_name": session["button_name"],
                        "run_at": session["run_at"], "status": "pending", "created_at": datetime.now(timezone.utc),
                    })
                    local = session["run_at"].astimezone(TZ).strftime("%d/%m/%Y %I:%M %p")
                    await event.respond(sc(f"Message scheduled successfully for {local} IST."))
                SESSIONS.pop(user.id, None)
        except Exception as exc:
            await event.respond(sc(str(exc)))

    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(_scheduler(client))

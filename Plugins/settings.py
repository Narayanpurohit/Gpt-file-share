"""Interactive owner/admin settings panel."""
import re
import asyncio
import json
import urllib.parse
import urllib.request
from telethon import Button, events
from telethon.tl.types import PeerChannel
from telethon.tl.functions.messages import ExportChatInviteRequest
from config import OWNER_ID
from db import get_user, get_settings, update_settings, add_admin, remove_admin, list_admins, add_force_sub, remove_force_sub, list_force_sub

SESSIONS = {}

SMALL_CAPS = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")
def sc(value):
    return str(value).lower().translate(SMALL_CAPS)


def _shortener_request(domain, api_key, destination):
    host = domain.strip().rstrip("/")
    if not host.startswith(("https://", "http://")):
        host = "https://" + host
    parsed = urllib.parse.urlparse(host)
    if not parsed.netloc or parsed.scheme not in ("http", "https"):
        raise ValueError("Please send a valid shortener domain.")
    endpoint = host + ("/api/" if not parsed.path or parsed.path == "/" else parsed.path.rstrip("/") + "/")
    query = urllib.parse.urlencode({"api": api_key, "url": destination})
    request = urllib.request.Request(endpoint + "?" + query, headers={"User-Agent": "GPTFileShare/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read(65536).decode("utf-8", "replace").strip()
    try:
        payload = json.loads(raw)
        if str(payload.get("status", "success")).lower() != "success":
            errors = payload.get("errors") or [payload.get("message") or "Shortener rejected the test URL."]
            raise ValueError("; ".join(map(str, errors)))
        result = payload.get("shortenedUrl") or payload.get("shortened_url") or payload.get("url")
    except json.JSONDecodeError:
        result = raw
    if not result:
        raise ValueError("Shortener response did not contain a shortened URL.")
    result = str(result).strip()
    if urllib.parse.urlparse(result).scheme not in ("http", "https"):
        raise ValueError("Shortener returned an invalid URL.")
    return result


async def shorten_url(domain, api_key, destination):
    return await asyncio.to_thread(_shortener_request, domain, api_key, destination)


async def allowed(uid):
    if uid == OWNER_ID:
        return True
    user = await get_user(uid)
    return bool(user and user.get("role") == "admin")

async def main(event):
    s = await get_settings()
    body = ("⚙️ " + sc("Bot Settings") + "\n\n" + sc("Auto Delete") + ": {} " + sc("seconds") +
            "\n" + sc("Custom Caption") + ": {}\n" + sc("Force Sub Channels") + ": {}\n" + sc("Bot Mode") + ": {}").format(
                s.get("auto_delete", 0), s.get("custom_caption", "{caption}"), len(s.get("force_sub", [])), sc("Public" if s.get("public_bot", True) else "Private"))
    await event.edit(body,
        buttons=[
            [Button.inline(sc("Force Sub"), b"st:fs"), Button.inline(sc("Admins"), b"st:admins")],
            [Button.inline(sc("Auto Delete"), b"st:auto"), Button.inline(sc("Caption"), b"st:caption")],
            [Button.inline(sc("Token Verification"), b"st:verify")],
            [Button.inline(sc("Bot Mode: Public" if s.get("public_bot", True) else "Bot Mode: Private"), b"st:togglepublic")]])

async def channels(event):
    items = await list_force_sub()
    body = "Force Sub Channels\n\n" + ("\n".join(
        "{}. {} | {} | {}".format(i+1, c.get("title", "Unknown"), c["channel_id"], c.get("mode", "force_sub"))
        for i, c in enumerate(items)) or "No channels configured.")
    buttons, row = [], []
    for c in items:
        row.append(Button.inline(c.get("title", str(c["channel_id"]))[:28], ("st:ch:" + str(c["channel_id"])).encode()))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([Button.inline("+ Add", b"st:chadd"), Button.inline("Back", b"st:home")])
    await event.edit(body, buttons=buttons)

async def channel_detail(event, cid):
    channel = next((x for x in await list_force_sub() if str(x["channel_id"]) == str(cid)), None)
    if not channel:
        return await channels(event)
    await event.edit("Channel: {}\nID: {}\nMode: {}".format(channel.get("title"), cid, channel.get("mode", "force_sub")),
        buttons=[
            [Button.inline("Change Mode", ("st:mode:" + str(cid)).encode()), Button.inline("Delete", ("st:del:" + str(cid)).encode())],
            [Button.inline("Back", b"st:fs")]])

async def admins(event):
    items = await list_admins()
    body = "Admins\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or "No admins.")
    await event.edit(body, buttons=[
        [Button.inline("Add", b"st:adminadd"), Button.inline("Remove", b"st:adminremove")],
        [Button.inline("Back", b"st:home")]])

def _save_prompt(user_id, event, step):
    SESSIONS[user_id] = {"step": step, "chat_id": event.chat_id, "message_id": event.message_id}

async def token_verification_menu(event):
    settings = await get_settings()
    state = bool(settings.get("token_verification", False))
    body = (sc("Token Verification Settings") + "\n\n" + sc("Status") + ": " + sc("ON" if state else "OFF") +
            "\n" + sc("Verify Time") + ": {} " + sc("seconds") +
            "\n" + sc("Min Verify Time") + ": {} " + sc("seconds") +
            "\n" + sc("Max Verify Time") + ": {} " + sc("seconds")).format(
                settings.get("verify_time", 86400), settings.get("min_verify_time", 5), settings.get("max_verify_time", 3600))
    await event.edit(body,
        buttons=[
            [Button.inline(sc("Shortner"), b"st:shortner"), Button.inline(sc("Tutorial"), b"st:tutorial")],
            [Button.inline(sc("Verify Time"), b"st:verifytime"), Button.inline(sc("OFF" if state else "ON"), b"st:toggleverify")],
            [Button.inline(sc("Min Verify Time"), b"st:minverify"), Button.inline(sc("Max Verify Time"), b"st:maxverify")],
            [Button.inline(sc("Back"), b"st:home")]])


async def shortner_menu(event, notice=None):
    settings = await get_settings()
    item = settings.get("shortner") or {}
    body = (sc("Shortner Settings") + "\n\n" + sc("Domain") + ": {}\n" + sc("API") + ": {}").format(
        item.get("domain") or sc("Not set"), item.get("api") or sc("Not set"))
    if notice:
        body = notice + "\n\n" + body
    await event.edit(body, buttons=[
        [Button.inline(sc("Set Shortner"), b"st:setshortner"), Button.inline(sc("Delete Shortner"), b"st:delshortner")],
        [Button.inline(sc("Back"), b"st:verify")]])


async def tutorial_menu(event, notice=None):
    settings = await get_settings()
    body = sc("Tutorial Settings") + "\n\n" + sc("Tutorial URL") + ": " + (settings.get("tutorial_url") or sc("Not set"))
    if notice:
        body = notice + "\n\n" + body
    await event.edit(body, buttons=[
        [Button.inline(sc("Set Tutorial"), b"st:settutorial"), Button.inline(sc("Delete Tutorial"), b"st:deltutorial")],
        [Button.inline(sc("Back"), b"st:verify")]])


async def verifytime_menu(event):
    settings = await get_settings()
    await event.edit((sc("Verification Timing") + "\n\n" + sc("Verify Time") + ": {} " + sc("seconds")).format(settings.get("verify_time", 86400)),
        buttons=[[Button.inline(sc("Set Time"), b"st:setverifytime")], [Button.inline(sc("Back"), b"st:verify")]])


async def shortner_menu_proxy(client, session, notice=None):
    from types import SimpleNamespace
    event = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
    await shortner_menu(event, notice)


async def tutorial_menu_proxy(client, session, notice=None):
    from types import SimpleNamespace
    event = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
    await tutorial_menu(event, notice)


async def verify_menu_proxy(client, session):
    from types import SimpleNamespace
    event = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
    await token_verification_menu(event)


def register(client):
    @client.on(events.NewMessage(pattern=r"^/settings(?:@\w+)?(?:\s|$)"))
    async def command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond("❌ Ye command sirf owner aur registered admins ke liye hai.")
        settings = await get_settings()
        body = ("⚙️ " + sc("Bot Settings") + "\n\n" + sc("Auto Delete") + ": {} " + sc("seconds") +
                "\n" + sc("Custom Caption") + ": {}\n" + sc("Force Sub Channels") + ": {}\n" + sc("Bot Mode") + ": {}").format(
                    settings.get("auto_delete", 0), settings.get("custom_caption", "{caption}"), len(settings.get("force_sub", [])), sc("Public" if settings.get("public_bot", True) else "Private"))
        await event.respond(body,
            buttons=[
                [Button.inline(sc("Force Sub"), b"st:fs"), Button.inline(sc("Admins"), b"st:admins")],
                [Button.inline(sc("Auto Delete"), b"st:auto"), Button.inline(sc("Caption"), b"st:caption")],
                [Button.inline(sc("Token Verification"), b"st:verify")],
                [Button.inline(sc("Bot Mode: Public" if settings.get("public_bot", True) else "Bot Mode: Private"), b"st:togglepublic")]])

    @client.on(events.CallbackQuery(pattern=rb"^st:"))
    async def callback(event):
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.answer("Access denied", alert=True)
        data = event.data.decode()
        if data == "st:togglepublic":
            if user.id != OWNER_ID:
                return await event.answer("Only the owner can change bot mode.", alert=True)
            current = await get_settings()
            enabled = not bool(current.get("public_bot", True))
            await update_settings({"public_bot": enabled})
            await main(event)
        elif data == "st:home":
            SESSIONS.pop(user.id, None)
            await main(event)
        elif data == "st:verify":
            SESSIONS.pop(user.id, None)
            await token_verification_menu(event)
        elif data == "st:shortner":
            SESSIONS.pop(user.id, None)
            await shortner_menu(event)
        elif data == "st:tutorial":
            SESSIONS.pop(user.id, None)
            await tutorial_menu(event)
        elif data == "st:verifytime":
            await verifytime_menu(event)
        elif data in ("st:setshortner", "st:settutorial", "st:setverifytime", "st:minverify", "st:maxverify"):
            steps = {"st:setshortner": "shortner_domain", "st:settutorial": "tutorial_url",
                     "st:setverifytime": "verify_time", "st:minverify": "min_verify_time", "st:maxverify": "max_verify_time"}
            prompts = {"shortner_domain": "sᴇɴᴅ ʏᴏᴜʀ sʜᴏʀᴛɴᴇʀ ᴅᴏᴍᴀɪɴ.", "tutorial_url": "sᴇɴᴅ ᴛʜᴇ ᴛᴜᴛᴏʀɪᴀʟ ᴜʀʟ.",
                       "verify_time": "sᴇɴᴅ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.", "min_verify_time": "sᴇɴᴅ ᴍɪɴɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.",
                       "max_verify_time": "sᴇɴᴅ ᴍᴀxɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs."}
            step = steps[data]
            _save_prompt(user.id, event, step)
            await event.edit(prompts[step], buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:delshortner":
            await update_settings({"shortner": None, "token_verification": False})
            await shortner_menu(event, "✅ sʜᴏʀᴛɴᴇʀ ᴅᴇʟᴇᴛᴇᴅ.")
        elif data == "st:deltutorial":
            await update_settings({"tutorial_url": None})
            await tutorial_menu(event, "✅ ᴛᴜᴛᴏʀɪᴀʟ ᴅᴇʟᴇᴛᴇᴅ.")
        elif data == "st:toggleverify":
            settings = await get_settings()
            enabled = bool(settings.get("token_verification", False))
            if not enabled and not (settings.get("shortner") or {}).get("domain") or (not enabled and not (settings.get("shortner") or {}).get("api")):
                return await event.answer("Set a working shortner first.", alert=True)
            await update_settings({"token_verification": not enabled})
            await token_verification_menu(event)
        elif data == "st:fs":
            await channels(event)
        elif data.startswith("st:ch:"):
            await channel_detail(event, data.split(":")[2])
        elif data == "st:chadd":
            _save_prompt(user.id, event, "channel")
            await event.edit("Channel ID ya @username bhejo. Bot ko channel access hona chahiye.", buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif data.startswith("st:mode:"):
            cid = data.split(":")[2]
            await event.edit("Select channel mode:", buttons=[
                [Button.inline("Force Sub", ("st:setmode:force_sub:" + cid).encode())],
                [Button.inline("Request to Join", ("st:setmode:request_to_join:" + cid).encode())],
                [Button.inline("Back", ("st:ch:" + cid).encode())]])
        elif data.startswith("st:setmode:"):
            _, _, mode, cid = data.split(":", 3)
            current = next((x for x in await list_force_sub() if int(x["channel_id"]) == int(cid)), None)
            if not current:
                return await channels(event)
            entity = await client.get_entity(PeerChannel(int(cid)))
            invite_link = "https://t.me/" + entity.username if getattr(entity, "username", None) else None
            try:
                invite = await client(ExportChatInviteRequest(peer=entity, request_needed=(mode == "request_to_join")))
                invite_link = invite.link
            except Exception:
                if mode == "request_to_join" or not invite_link:
                    return await event.answer("Bot ko invite link create karne ke liye channel admin rights chahiye.", alert=True)
            await add_force_sub(int(cid), current.get("title", str(cid)), mode, invite_link)
            await channel_detail(event, cid)
        elif data.startswith("st:del:"):
            await remove_force_sub(int(data.split(":")[2]))
            await event.edit("✅ Channel deleted.", buttons=[[Button.inline("Back", b"st:fs")]])
        elif data == "st:admins":
            await admins(event)
        elif data in ("st:adminadd", "st:adminremove"):
            _save_prompt(user.id, event, "add_admin" if data.endswith("add") else "remove_admin")
            await event.edit("User ID bhejo:", buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif data in ("st:auto", "st:caption"):
            _save_prompt(user.id, event, "auto" if data == "st:auto" else "caption")
            settings = await get_settings()
            prompt = "Auto delete seconds bhejo (0 = disable)." if data == "st:auto" else (
                "Custom caption template bhejo.\nVariables: {caption}, {filename}, {file_size}\nCurrent: " +
                settings.get("custom_caption", "{caption}"))
            await event.edit(prompt, buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif data == "st:cancel":
            SESSIONS.pop(user.id, None)
            await main(event)
        elif data.startswith("st:newmode:"):
            _, _, mode, cid = data.split(":", 3)
            session = SESSIONS.get(user.id)
            if not session or session.get("step") != "channel_mode":
                return await event.answer("Add channel flow expired.", alert=True)
            entity = await client.get_entity(PeerChannel(int(cid)))
            invite_link = "https://t.me/" + entity.username if getattr(entity, "username", None) else None
            try:
                invite = await client(ExportChatInviteRequest(peer=entity, request_needed=(mode == "request_to_join")))
                invite_link = invite.link
            except Exception:
                if mode == "request_to_join" or not invite_link:
                    return await event.answer("Bot ko invite link create karne ke liye channel admin rights chahiye.", alert=True)
            await add_force_sub(int(cid), session["title"], mode, invite_link)
            SESSIONS.pop(user.id, None)
            await channels(event)

    async def input_handler(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        session = SESSIONS.get(user.id)
        if not session or not await allowed(user.id):
            return
        value = (event.raw_text or "").strip()
        if not value or value.startswith("/"):
            return
        try:
            step = session["step"]
            if step == "shortner_domain":
                if len(value) > 255 or " " in value:
                    raise ValueError("Send a valid domain name.")
                session.update({"step": "shortner_api", "domain": value})
                await client.edit_message(session["chat_id"], session["message_id"], "sᴇɴᴅ ʏᴏᴜʀ sʜᴏʀᴛɴᴇʀ ᴀᴘɪ ᴋᴇʏ.",
                    buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
            elif step == "shortner_api":
                domain = session["domain"]
                bot = await client.get_me()
                test_url = "https://t.me/{}?start=shortner_test".format(bot.username)
                short_url = await shorten_url(domain, value, test_url)
                await update_settings({"shortner": {"domain": domain, "api": value}})
                SESSIONS.pop(user.id, None)
                await shortner_menu_proxy(client, session, "✅ sʜᴏʀᴛɴᴇʀ ᴛᴇsᴛ sᴜᴄᴄᴇssғᴜʟ.\n" + short_url)
            elif step == "tutorial_url":
                parsed = urllib.parse.urlparse(value)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValueError("Send a valid http(s) tutorial URL.")
                await update_settings({"tutorial_url": value})
                SESSIONS.pop(user.id, None)
                await tutorial_menu_proxy(client, session, "✅ ᴛᴜᴛᴏʀɪᴀʟ sᴀᴠᴇᴅ.")
            elif step in ("verify_time", "min_verify_time", "max_verify_time"):
                seconds = int(value)
                if seconds < 1 or seconds > 2592000:
                    raise ValueError("Enter a value between 1 and 2592000 seconds.")
                settings = await get_settings()
                minimum = seconds if step == "min_verify_time" else int(settings.get("min_verify_time", 5))
                maximum = seconds if step == "max_verify_time" else int(settings.get("max_verify_time", 3600))
                if minimum >= maximum:
                    raise ValueError("Minimum verification time must be less than maximum time.")
                await update_settings({step: seconds})
                SESSIONS.pop(user.id, None)
                await verify_menu_proxy(client, session)
            elif step == "channel":
                if value.lstrip("-").isdigit():
                    raw_id = int(value)
                    raw_id = int(str(abs(raw_id))[3:]) if str(abs(raw_id)).startswith("100") else abs(raw_id)
                    entity = await client.get_entity(PeerChannel(raw_id))
                else:
                    entity = await client.get_entity(value)
                await client.get_permissions(entity, await client.get_me())
                cid = int(entity.id)
                title = getattr(entity, "title", None) or getattr(entity, "username", None) or str(cid)
                session.update({"step": "channel_mode", "channel_id": cid, "title": title})
                await client.edit_message(session["chat_id"], session["message_id"],
                    "Channel verified.\nName: {}\nID: {}\nMode select karo:".format(title, cid),
                    buttons=[
                        [Button.inline("Force Sub", ("st:newmode:force_sub:" + str(cid)).encode())],
                        [Button.inline("Request to Join", ("st:newmode:request_to_join:" + str(cid)).encode())],
                        [Button.inline("Cancel", b"st:cancel")]])
            elif step == "add_admin":
                if not value.isdigit():
                    raise ValueError("Numeric user ID bhejo.")
                target_id = int(value)
                target = await get_user(target_id)
                if not target:
                    raise ValueError("User database mein nahi mila. Pehle user ko bot par /start karna hoga.")
                if target_id == OWNER_ID:
                    raise ValueError("Owner ko admin banane ki zaroorat nahi.")
                await add_admin(target_id)
                SESSIONS.pop(user.id, None)
                items = await list_admins()
                body = "Admins\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or "No admins.")
                await client.edit_message(session["chat_id"], session["message_id"], "✅ Admin added.\n\n" + body,
                    buttons=[[Button.inline("Add", b"st:adminadd"), Button.inline("Remove", b"st:adminremove")],
                             [Button.inline("Back", b"st:home")]])
            elif step == "remove_admin":
                if not value.isdigit():
                    raise ValueError("Numeric user ID bhejo.")
                target_id = int(value)
                if target_id == OWNER_ID:
                    raise ValueError("Owner ko remove nahi kar sakte.")
                await remove_admin(target_id)
                SESSIONS.pop(user.id, None)
                items = await list_admins()
                body = "Admins\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or "No admins.")
                await client.edit_message(session["chat_id"], session["message_id"], "✅ Admin removed.\n\n" + body,
                    buttons=[[Button.inline("Add", b"st:adminadd"), Button.inline("Remove", b"st:adminremove")],
                             [Button.inline("Back", b"st:home")]])
            elif step == "auto":
                seconds = int(value)
                if seconds < 0 or seconds > 604800:
                    raise ValueError("0 se 604800 seconds ke beech value bhejo.")
                await update_settings({"auto_delete": seconds})
                SESSIONS.pop(user.id, None)
                await client.edit_message(session["chat_id"], session["message_id"], "✅ Auto Delete: {} seconds".format(seconds),
                    buttons=[[Button.inline("Back to Settings", b"st:home")]])
            elif step == "caption":
                if len(value) > 900:
                    raise ValueError("Caption template 900 characters se chhota rakho.")
                if re.search(r"\{(?!caption\}|filename\}|file_size\})", value):
                    raise ValueError("Allowed variables: {caption}, {filename}, {file_size}.")
                await update_settings({"custom_caption": value})
                SESSIONS.pop(user.id, None)
                await client.edit_message(session["chat_id"], session["message_id"], "✅ Custom caption updated.",
                    buttons=[[Button.inline("Back to Settings", b"st:home")]])
        except Exception as exc:
            await event.respond("❌ {}".format(exc))

    client.add_event_handler(input_handler, events.NewMessage(incoming=True))

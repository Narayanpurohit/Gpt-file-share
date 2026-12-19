"""Interactive owner/admin settings panel."""
import re
import asyncio
import json
import urllib.parse
import urllib.request
from telethon import Button, events
from telethon.tl.types import PeerChannel
from telethon.tl.functions.messages import ExportChatInviteRequest
from config import OWNER_ID, LOG_CHANNEL_ID
from db import get_user, get_settings, update_settings, get_f_shortners, add_admin, remove_admin, list_admins, add_force_sub, remove_force_sub, list_force_sub

from Plugins.text import sc

SESSIONS = {}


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
            [Button.inline(sc("F Token Verification"), b"st:fverify")],
            [Button.inline(sc("Set Channels"), b"sets:home")],
            [Button.inline(sc("Premium"), b"st:premium"), Button.inline(sc("Loading Sticker"), b"st:loading")],
            [Button.inline(sc("Bot Mode: Public" if s.get("public_bot", True) else "Bot Mode: Private"), b"st:togglepublic")]])

async def channels(event):
    items = await list_force_sub()
    body = sc("Force Sub Channels") + "\n\n" + ("\n".join(
        "{}. {} | {} | {}".format(i+1, c.get("title", "Unknown"), c["channel_id"], c.get("mode", "force_sub"))
        for i, c in enumerate(items)) or sc("No channels configured."))
    buttons, row = [], []
    for c in items:
        row.append(Button.inline(sc(c.get("title", str(c["channel_id"]))[:28]), ("st:ch:" + str(c["channel_id"])).encode()))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)
    buttons.append([Button.inline(sc("+ Add"), b"st:chadd"), Button.inline(sc("Back"), b"st:home")])
    await event.edit(body, buttons=buttons)

async def channel_detail(event, cid):
    channel = next((x for x in await list_force_sub() if str(x["channel_id"]) == str(cid)), None)
    if not channel:
        return await channels(event)
    url_status = sc("Set") if channel.get("custom_url") else sc("Not set")
    await event.edit(sc("Channel: {}\nID: {}\nMode: {}\nCustom URL: {}").format(
        channel.get("title"), cid, channel.get("mode", "force_sub"), url_status),
        buttons=[
            [Button.inline(sc("Change Mode"), ("st:mode:" + str(cid)).encode()), Button.inline(sc("Delete"), ("st:del:" + str(cid)).encode())],
            [Button.inline(sc("Set URL"), ("st:seturl:" + str(cid)).encode()), Button.inline(sc("Delete URL"), ("st:delurl:" + str(cid)).encode())],
            [Button.inline(sc("Back"), b"st:fs")]])

async def admins(event):
    items = await list_admins()
    body = sc("Admins") + "\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or sc("No admins."))
    await event.edit(body, buttons=[
        [Button.inline(sc("Add"), b"st:adminadd"), Button.inline(sc("Remove"), b"st:adminremove")],
        [Button.inline(sc("Back"), b"st:home")]])

def _save_prompt(user_id, event, step):
    SESSIONS[user_id] = {"step": step, "chat_id": event.chat_id, "message_id": event.message_id}

async def auto_delete_menu(event):
    settings = await get_settings()
    body = (sc("Auto Delete Settings") + "\n\n" + sc("Message") + ": " +
            sc("Custom" if settings.get("auto_delete_msg") else "Default") + "\n" +
            sc("Time") + ": {} " + sc("seconds")).format(settings.get("auto_delete", 0))
    await event.edit(body, buttons=[
        [Button.inline(sc("Auto Delete Msg"), b"st:automsg")],
        [Button.inline(sc("Auto Delete Time"), b"st:autotime")],
        [Button.inline(sc("Back"), b"st:home")]])


async def text_setting_menu(event, title, setting_key, set_callback, back_callback):
    settings = await get_settings()
    status = sc("Custom text saved") if settings.get(setting_key) else sc("Using the current default message")
    await event.edit(sc(title) + "\n\n" + sc("Status") + ": " + status, buttons=[
        [Button.inline(sc("Set Text"), set_callback.encode())],
        [Button.inline(sc("Back"), back_callback.encode())]])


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
            [Button.inline(sc("Verification Message"), b"st:verifymsg")],
            [Button.inline(sc("Back"), b"st:home")]])


async def f_token_verification_menu(event, notice=None):
    settings = await get_settings()
    body = (sc("F Token Verification Settings") + "\n\n" + sc("Shortners") + ": {}\n" +
            sc("Min Verify Time") + ": {} " + sc("seconds") + "\n" + sc("Max Verify Time") + ": {} " + sc("seconds")).format(
                len(await get_f_shortners()), settings.get("f_min_verify_time", 5), settings.get("f_max_verify_time", 3600))
    if notice: body = notice + "\n\n" + body
    await event.edit(body, buttons=[
        [Button.inline(sc("Shortners"), b"st:fshortners")],
        [Button.inline(sc("Min Verify Time"), b"st:fminverify"), Button.inline(sc("Max Verify Time"), b"st:fmaxverify")],
        [Button.inline(sc("Back"), b"st:home")]])


async def f_shortners_menu(event, notice=None):
    items = await get_f_shortners()
    body = sc("F Token Shortners") + "\n\n" + ("\n".join(
        "{}: {}".format(sc("Shortner {}".format(i + 1)), sc("Set" if item.get("domain") and item.get("api") else "Not set"))
        for i, item in enumerate(items)) or sc("No shortners added yet."))
    if notice: body = notice + "\n\n" + body
    buttons = []
    for i in range(len(items)):
        buttons.append([Button.inline(sc("Shortner {}".format(i + 1)), ("st:fshortner:item:" + str(i)).encode()),
                        Button.inline(sc("X"), ("st:fshortner:del:" + str(i)).encode())])
    buttons.append([Button.inline(sc("+Add"), b"st:fshortner:add"), Button.inline(sc("Back"), b"st:fverify")])
    await event.edit(body, buttons=buttons)


async def f_shortner_detail_menu(event, index, notice=None):
    items = await get_f_shortners()
    if index < 0 or index >= len(items): return await f_shortners_menu(event)
    item = items[index] or {}
    body = (sc("Shortner {} Settings".format(index + 1)) + "\n\n" + sc("Domain") + ": {}\n" +
            sc("API") + ": {}\n" + sc("Tutorial URL") + ": {}\n" + sc("Tutorial") + ": {}\n" +
            sc("Verification Message") + ": {}").format(item.get("domain") or sc("Not set"), sc("Set" if item.get("api") else "Not set"),
                item.get("tutorial_url") or sc("Not set"), sc("ON" if item.get("tutorial_enabled") else "OFF"),
                sc("Custom" if item.get("verification_msg") else "Default"))
    if notice: body = notice + "\n\n" + body
    i = str(index)
    await event.edit(body, buttons=[
        [Button.inline(sc("Shortner"), ("st:fshortner:seturl:" + i).encode()), Button.inline(sc("Tutorial URL"), ("st:fshortner:tutorialurl:" + i).encode())],
        [Button.inline(sc("Tutorial " + ("OFF" if item.get("tutorial_enabled") else "ON")), ("st:fshortner:toggletutorial:" + i).encode()), Button.inline(sc("Verification Msg"), ("st:fshortner:verifymsg:" + i).encode())],
        [Button.inline(sc("Back"), b"st:fshortners")]])


async def f_shortner_detail_proxy(client, session, notice=None):
    from types import SimpleNamespace
    event = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
    await f_shortner_detail_menu(event, int(session.get("shortner_index", 0)), notice)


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


async def premium_menu(event):
    settings = await get_settings()
    enabled = bool(settings.get("premium_enabled", False))
    body = (sc("Premium Settings") + "\n\n" + sc("Premium") + ": " + sc("ON" if enabled else "OFF") +
            "\n" + sc("QR Image") + ": " + sc("Set" if settings.get("qr_image_message_id") else "Not Set") +
            "\n" + sc("Premium Text") + ": " + sc("Set" if settings.get("premium_text") else "Not Set") +
            "\n" + sc("Send Screenshot") + ": " + sc("ON" if settings.get("send_screenshot") else "OFF"))
    await event.edit(body, buttons=[[Button.inline(sc("QR Image"), b"st:qr"), Button.inline(sc("Premium Text"), b"st:ptext")],
        [Button.inline(sc("Set Send Screenshot"), b"st:screenshot")],
        [Button.inline(sc("Turn " + ("OFF" if enabled else "ON")), b"st:togglepremium")],
        [Button.inline(sc("Back"), b"st:home")]])

async def qr_menu(event, notice=None):
    settings = await get_settings()
    body = sc("QR Image Settings") + "\n\n" + sc("Status") + ": " + sc("Set" if settings.get("qr_image_message_id") else "Not Set")
    if notice: body = notice + "\n\n" + body
    await event.edit(body, buttons=[[Button.inline(sc("Set Image"), b"st:setqr"), Button.inline(sc("See Image"), b"st:seeqr")],
        [Button.inline(sc("Delete Image"), b"st:delqr")], [Button.inline(sc("Back"), b"st:premium")]])

async def premium_text_menu(event, notice=None):
    settings = await get_settings()
    body = sc("Premium Text Settings") + "\n\n" + sc("Status") + ": " + sc("Set" if settings.get("premium_text") else "Not Set")
    if notice: body = notice + "\n\n" + body
    await event.edit(body, buttons=[[Button.inline(sc("Set Text"), b"st:setptext"), Button.inline(sc("See Text"), b"st:seetext")],
        [Button.inline(sc("Back"), b"st:premium")]])

async def screenshot_menu(event, notice=None):
    settings = await get_settings(); enabled = bool(settings.get("send_screenshot", False))
    username = settings.get("screenshot_username") or sc("Not Set")
    shown = ("@" + str(username).lstrip("@")) if settings.get("screenshot_username") else str(username)
    body = sc("Send Screenshot Settings") + "\n\n" + sc("Username") + ": " + shown + "\n" + sc("Status") + ": " + sc("ON" if enabled else "OFF")
    if notice: body = notice + "\n\n" + body
    await event.edit(body, buttons=[[Button.inline(sc("Set Username"), b"st:setusername")],
        [Button.inline(sc("Turn " + ("OFF" if enabled else "ON")), b"st:togglescreenshot")], [Button.inline(sc("Back"), b"st:premium")]])

async def loading_menu(event, notice=None):
    settings = await get_settings(); enabled = bool(settings.get("loading_sticker_enabled", False))
    body = sc("Loading Sticker Settings") + "\n\n" + sc("File") + ": " + sc("Set" if settings.get("loading_sticker_message_id") else "Not Set") + "\n" + sc("Status") + ": " + sc("ON" if enabled else "OFF")
    if notice: body = notice + "\n\n" + body
    await event.edit(body, buttons=[[Button.inline(sc("Set File"), b"st:setloading")],
        [Button.inline(sc("Turn " + ("OFF" if enabled else "ON")), b"st:toggleloading")], [Button.inline(sc("Back"), b"st:home")]])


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


async def f_verify_menu_proxy(client, session, notice=None):
    from types import SimpleNamespace
    event = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
    await f_token_verification_menu(event, notice)




def register(client):
    @client.on(events.NewMessage(pattern=r"^/settings(?:@\w+)?(?:\s|$)"))
    async def command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond(sc("❌ This command is available to the owner and registered admins only."))
        settings = await get_settings()
        body = ("⚙️ " + sc("Bot Settings") + "\n\n" + sc("Auto Delete") + ": {} " + sc("seconds") +
                "\n" + sc("Custom Caption") + ": {}\n" + sc("Force Sub Channels") + ": {}\n" + sc("Bot Mode") + ": {}").format(
                    settings.get("auto_delete", 0), settings.get("custom_caption", "{caption}"), len(settings.get("force_sub", [])), sc("Public" if settings.get("public_bot", True) else "Private"))
        await event.respond(body,
            buttons=[
                [Button.inline(sc("Force Sub"), b"st:fs"), Button.inline(sc("Admins"), b"st:admins")],
                [Button.inline(sc("Auto Delete"), b"st:auto"), Button.inline(sc("Caption"), b"st:caption")],
                [Button.inline(sc("Token Verification"), b"st:verify")],
            [Button.inline(sc("F Token Verification"), b"st:fverify")],
            [Button.inline(sc("Set Channels"), b"sets:home")],
                [Button.inline(sc("Premium"), b"st:premium"), Button.inline(sc("Loading Sticker"), b"st:loading")],
                [Button.inline(sc("Bot Mode: Public" if settings.get("public_bot", True) else "Bot Mode: Private"), b"st:togglepublic")]])

    @client.on(events.CallbackQuery(pattern=rb"^st:"))
    async def callback(event):
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.answer(sc("Access denied"), alert=True)
        data = event.data.decode()
        if data == "st:togglepublic":
            current = await get_settings()
            enabled = not bool(current.get("public_bot", True))
            await update_settings({"public_bot": enabled})
            from Plugins.commands import refresh_command_menu
            await refresh_command_menu(event.client, public_bot=enabled)
            await main(event)
        elif data == "st:home":
            SESSIONS.pop(user.id, None)
            await main(event)
        elif data == "st:premium":
            SESSIONS.pop(user.id, None); await premium_menu(event)
        elif data == "st:qr":
            SESSIONS.pop(user.id, None); await qr_menu(event)
        elif data == "st:ptext":
            SESSIONS.pop(user.id, None); await premium_text_menu(event)
        elif data == "st:screenshot":
            SESSIONS.pop(user.id, None); await screenshot_menu(event)
        elif data == "st:loading":
            SESSIONS.pop(user.id, None); await loading_menu(event)
        elif data == "st:togglepremium":
            cur = await get_settings(); await update_settings({"premium_enabled": not bool(cur.get("premium_enabled", False))}); await premium_menu(event)
        elif data == "st:togglescreenshot":
            cur = await get_settings(); await update_settings({"send_screenshot": not bool(cur.get("send_screenshot", False))}); await screenshot_menu(event)
        elif data == "st:toggleloading":
            cur = await get_settings(); enabled = not bool(cur.get("loading_sticker_enabled", False))
            if enabled and not cur.get("loading_sticker_message_id"): return await event.answer(sc("Set a loading sticker file first."), alert=True)
            await update_settings({"loading_sticker_enabled": enabled}); await loading_menu(event)
        elif data == "st:setqr":
            if not LOG_CHANNEL_ID: return await event.answer(sc("Log channel is not configured."), alert=True)
            _save_prompt(user.id, event, "qr_image"); await event.edit(sc("Send the QR image now. It will be saved to the log channel."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:seeqr":
            await event.answer(sc("Use /upgrade to view the QR image."), alert=True)
        elif data == "st:delqr":
            cur = await get_settings()
            if cur.get("qr_image_chat_id") and cur.get("qr_image_message_id"):
                try: await client.delete_messages(int(cur["qr_image_chat_id"]), int(cur["qr_image_message_id"]))
                except Exception: pass
            await update_settings({"qr_image_chat_id": None, "qr_image_message_id": None}); await qr_menu(event, sc("QR image deleted."))
        elif data == "st:setptext":
            _save_prompt(user.id, event, "premium_text")
            await event.edit(sc("Send the premium message. HTML tags supported: <b>, <strong>, <i>, <em>, <u>, <s>, <code>, <pre>, <a href=...>."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:seetext":
            await event.answer(sc("Use /upgrade to view the premium text."), alert=True)
        elif data == "st:setusername":
            _save_prompt(user.id, event, "screenshot_username"); await event.edit(sc("Send the Telegram username for screenshot submission, with or without @."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:setloading":
            if not LOG_CHANNEL_ID: return await event.answer(sc("Log channel is not configured."), alert=True)
            _save_prompt(user.id, event, "loading_sticker"); await event.edit(sc("Send a sticker or file to use as the loading sticker."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:verify":
            SESSIONS.pop(user.id, None)
            await token_verification_menu(event)
        elif data == "st:fverify":
            SESSIONS.pop(user.id, None)
            await f_token_verification_menu(event)
        elif data == "st:fshortners":
            SESSIONS.pop(user.id, None); await f_shortners_menu(event)
        elif data == "st:fshortner:add":
            items = await get_f_shortners(); items.append({}); await update_settings({"f_shortners": items}); await f_shortners_menu(event)
        elif data.startswith("st:fshortner:del:"):
            index = int(data.rsplit(":", 1)[1]); items = await get_f_shortners()
            if 0 <= index < len(items): items.pop(index); await update_settings({"f_shortners": items})
            await f_shortners_menu(event, sc("Shortner deleted."))
        elif data.startswith("st:fshortner:item:"):
            SESSIONS.pop(user.id, None); await f_shortner_detail_menu(event, int(data.rsplit(":", 1)[1]))
        elif data.startswith("st:fshortner:seturl:"):
            index = int(data.rsplit(":", 1)[1]); _save_prompt(user.id, event, "f_shortner_domain"); SESSIONS[user.id]["shortner_index"] = index
            await event.edit(sc("Send the shortner domain for Shortner {}.").format(index + 1), buttons=[[Button.inline(sc("Cancel"), ("st:fshortner:item:" + str(index)).encode())]])
        elif data.startswith("st:fshortner:tutorialurl:"):
            index = int(data.rsplit(":", 1)[1]); _save_prompt(user.id, event, "f_shortner_tutorial_url"); SESSIONS[user.id]["shortner_index"] = index
            await event.edit(sc("Send the tutorial URL for Shortner {}.").format(index + 1), buttons=[[Button.inline(sc("Cancel"), ("st:fshortner:item:" + str(index)).encode())]])
        elif data.startswith("st:fshortner:toggletutorial:"):
            index = int(data.rsplit(":", 1)[1]); items = await get_f_shortners()
            if not 0 <= index < len(items): return await f_shortners_menu(event)
            enabled = not bool(items[index].get("tutorial_enabled", False))
            if enabled and not items[index].get("tutorial_url"): return await event.answer(sc("Set the tutorial URL first."), alert=True)
            items[index]["tutorial_enabled"] = enabled; await update_settings({"f_shortners": items}); await f_shortner_detail_menu(event, index)
        elif data.startswith("st:fshortner:verifymsg:"):
            index = int(data.rsplit(":", 1)[1]); _save_prompt(user.id, event, "f_shortner_verification_msg"); SESSIONS[user.id]["shortner_index"] = index
            await event.edit(sc("Send the verification message for Shortner {}. HTML formatting is supported.").format(index + 1), buttons=[[Button.inline(sc("Cancel"), ("st:fshortner:item:" + str(index)).encode())]])
        elif data == "st:shortner":
            SESSIONS.pop(user.id, None)
            await shortner_menu(event)
        elif data == "st:tutorial":
            SESSIONS.pop(user.id, None)
            await tutorial_menu(event)
        elif data == "st:verifytime":
            await verifytime_menu(event)
        elif data == "st:verifymsg":
            await text_setting_menu(event, "Verification Message", "verification_msg", "st:setverifymsg", "st:verify")
        elif data == "st:linkmsg":
            await text_setting_menu(event, "Link Base Verification Message", "link_verification_msg", "st:setlinkmsg", "st:fverify")
        elif data == "st:automsg":
            await text_setting_menu(event, "Auto Delete Message", "auto_delete_msg", "st:setautomsg", "st:auto")
        elif data in ("st:setverifymsg", "st:setlinkmsg", "st:setautomsg"):
            step = {"st:setverifymsg": "verification_msg", "st:setlinkmsg": "link_verification_msg", "st:setautomsg": "auto_delete_msg"}[data]
            _save_prompt(user.id, event, step)
            prompt = sc("Send the verification message. HTML formatting is supported.") if step != "auto_delete_msg" else (sc("Send the auto-delete notice text. Use ") + "{seconds}" + sc(" for the time. HTML formatting is supported."))
            await event.edit(prompt, buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:autotime":
            _save_prompt(user.id, event, "auto")
            await event.edit(sc("Send the auto-delete time in seconds (0 = disabled)."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data in ("st:setshortner", "st:settutorial", "st:setverifytime", "st:minverify", "st:maxverify",
                      "st:fminverify", "st:fmaxverify"):
            steps = {"st:setshortner": "shortner_domain", "st:settutorial": "tutorial_url",
                     "st:setverifytime": "verify_time", "st:minverify": "min_verify_time", "st:maxverify": "max_verify_time",
                     "st:fminverify": "f_min_verify_time", "st:fmaxverify": "f_max_verify_time"}
            prompts = {"shortner_domain": "sᴇɴᴅ ʏᴏᴜʀ sʜᴏʀᴛɴᴇʀ ᴅᴏᴍᴀɪɴ.", "tutorial_url": "sᴇɴᴅ ᴛʜᴇ ᴛᴜᴛᴏʀɪᴀʟ ᴜʀʟ.",
                       "verify_time": "sᴇɴᴅ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.", "min_verify_time": "sᴇɴᴅ ᴍɪɴɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.",
                       "max_verify_time": "sᴇɴᴅ ᴍᴀxɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.",
                       "f_min_verify_time": "sᴇɴᴅ ғ ᴛᴏᴋᴇɴ ᴍɪɴɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs.",
                       "f_max_verify_time": "sᴇɴᴅ ғ ᴛᴏᴋᴇɴ ᴍᴀxɪᴍᴜᴍ ᴠᴇʀɪғʏ ᴛɪᴍᴇ ɪɴ sᴇᴄᴏɴᴅs."}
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
                return await event.answer(sc("Set a working shortner first."), alert=True)
            await update_settings({"token_verification": not enabled})
            await token_verification_menu(event)
        elif data == "st:fs":
            await channels(event)
        elif data.startswith("st:ch:"):
            SESSIONS.pop(user.id, None)
            await channel_detail(event, data.split(":")[2])
        elif data == "st:chadd":
            _save_prompt(user.id, event, "channel")
            await event.edit(sc("Send the channel ID or @username. The bot must have access to the channel."), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data.startswith("st:seturl:"):
            cid = data.split(":")[2]
            channel = next((x for x in await list_force_sub() if str(x["channel_id"]) == str(cid)), None)
            if not channel:
                return await channels(event)
            _save_prompt(user.id, event, "force_sub_url")
            SESSIONS[user.id]["channel_id"] = int(cid)
            await event.edit(
                sc("Send the custom join URL for {}.").format(channel.get("title", cid)),
                buttons=[[Button.inline(sc("Cancel"), ("st:ch:" + str(cid)).encode())]]
            )
        elif data.startswith("st:delurl:"):
            cid = int(data.split(":")[2])
            channel = next((x for x in await list_force_sub() if int(x["channel_id"]) == cid), None)
            if not channel:
                return await channels(event)
            await update_settings(
                {"force_sub.$[channel].custom_url": None},
                array_filters=[{"channel.channel_id": cid}]
            )
            await channel_detail(event, cid)
        elif data.startswith("st:mode:"):
            cid = data.split(":")[2]
            await event.edit(sc("Select channel mode:"), buttons=[
                [Button.inline(sc("Force Sub"), ("st:setmode:force_sub:" + cid).encode())],
                [Button.inline(sc("Request to Join"), ("st:setmode:request_to_join:" + cid).encode())],
                [Button.inline(sc("Back"), ("st:ch:" + cid).encode())]])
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
                    return await event.answer(sc("The bot needs channel admin rights to create an invite link."), alert=True)
            await add_force_sub(int(cid), current.get("title", str(cid)), mode, invite_link)
            if current.get("custom_url"):
                await update_settings(
                    {"force_sub.$[channel].custom_url": current["custom_url"]},
                    array_filters=[{"channel.channel_id": int(cid)}]
                )
            await channel_detail(event, cid)
        elif data.startswith("st:del:"):
            await remove_force_sub(int(data.split(":")[2]))
            await event.edit(sc("✅ Channel deleted."), buttons=[[Button.inline(sc("Back"), b"st:fs")]])
        elif data == "st:admins":
            await admins(event)
        elif data in ("st:adminadd", "st:adminremove"):
            _save_prompt(user.id, event, "add_admin" if data.endswith("add") else "remove_admin")
            await event.edit(sc("Send the user ID:"), buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:auto":
            await auto_delete_menu(event)
        elif data == "st:caption":
            _save_prompt(user.id, event, "caption")
            settings = await get_settings()
            prompt = sc("Send the custom caption template.\nVariables: {caption}, {filename}, {file_size}\nCurrent: ") + settings.get("custom_caption", "{caption}")
            await event.edit(prompt, buttons=[[Button.inline(sc("Cancel"), b"st:cancel")]])
        elif data == "st:cancel":
            session = SESSIONS.pop(user.id, None) or {}
            if session.get("step", "").startswith("f_shortner"):
                await f_shortner_detail_menu(event, int(session.get("shortner_index", 0)))
            else:
                await main(event)
        elif data.startswith("st:newmode:"):
            _, _, mode, cid = data.split(":", 3)
            session = SESSIONS.get(user.id)
            if not session or session.get("step") != "channel_mode":
                return await event.answer(sc("Add channel flow expired."), alert=True)
            entity = await client.get_entity(PeerChannel(int(cid)))
            invite_link = "https://t.me/" + entity.username if getattr(entity, "username", None) else None
            try:
                invite = await client(ExportChatInviteRequest(peer=entity, request_needed=(mode == "request_to_join")))
                invite_link = invite.link
            except Exception:
                if mode == "request_to_join" or not invite_link:
                    return await event.answer(sc("The bot needs channel admin rights to create an invite link."), alert=True)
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
        step = session.get("step")
        if step in ("qr_image", "loading_sticker"):
            if not event.message.media: return await event.respond(sc("Please send an image, sticker, or file."))
            if step == "qr_image" and not event.message.photo and not (event.message.document and (event.message.file.mime_type or "").startswith("image/")):
                return await event.respond(sc("Please send a valid image for the QR code."))
            try:
                logged = await client.forward_messages(int(LOG_CHANNEL_ID), event.message)
                if isinstance(logged, list): logged = logged[0] if logged else None
                if not logged: raise RuntimeError("Telegram did not return the log message")
                cur = await get_settings()
                if step == "qr_image":
                    if cur.get("qr_image_chat_id") and cur.get("qr_image_message_id"):
                        try: await client.delete_messages(int(cur["qr_image_chat_id"]), int(cur["qr_image_message_id"]))
                        except Exception: pass
                    await update_settings({"qr_image_chat_id": int(LOG_CHANNEL_ID), "qr_image_message_id": int(logged.id)})
                    SESSIONS.pop(user.id, None); from types import SimpleNamespace
                    proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k)); await qr_menu(proxy, sc("QR image saved."))
                else:
                    if cur.get("loading_sticker_chat_id") and cur.get("loading_sticker_message_id"):
                        try: await client.delete_messages(int(cur["loading_sticker_chat_id"]), int(cur["loading_sticker_message_id"]))
                        except Exception: pass
                    await update_settings({"loading_sticker_chat_id": int(LOG_CHANNEL_ID), "loading_sticker_message_id": int(logged.id)})
                    SESSIONS.pop(user.id, None); from types import SimpleNamespace
                    proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k)); await loading_menu(proxy, sc("Loading sticker saved."))
            except Exception as exc:
                await event.respond(sc("Could not save the media to the log channel. Check bot permissions.") + "\n" + sc(str(exc)))
            return
        if not value or value.startswith("/"): return
        try:
            step = session["step"]
            if step in ("verification_msg", "link_verification_msg", "auto_delete_msg"):
                if len(value) > 4000:
                    raise ValueError("Message must be 4000 characters or fewer.")
                await update_settings({step: value})
                SESSIONS.pop(user.id, None)
                from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
                if step == "auto_delete_msg":
                    await text_setting_menu(proxy, "Auto Delete Message", "auto_delete_msg", "st:setautomsg", "st:auto")
                elif step == "verification_msg":
                    await text_setting_menu(proxy, "Verification Message", "verification_msg", "st:setverifymsg", "st:verify")
                else:
                    await text_setting_menu(proxy, "Link Base Verification Message", "link_verification_msg", "st:setlinkmsg", "st:fverify")
            elif step == "f_shortner_verification_msg":
                if len(value) > 4000: raise ValueError("Message must be 4000 characters or fewer.")
                items = await get_f_shortners(); index = int(session.get("shortner_index", -1))
                if not 0 <= index < len(items): raise ValueError("The selected shortner no longer exists.")
                items[index]["verification_msg"] = value; await update_settings({"f_shortners": items})
                SESSIONS.pop(user.id, None); await f_shortner_detail_proxy(client, session, sc("Verification message saved."))
            elif step == "force_sub_url":
                parsed = urllib.parse.urlparse(value)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValueError("Send a valid URL starting with https:// or http://.")
                cid = int(session["channel_id"])
                channel = next((x for x in await list_force_sub() if int(x["channel_id"]) == cid), None)
                if not channel:
                    raise ValueError("The selected Force Sub channel no longer exists.")
                await update_settings(
                    {"force_sub.$[channel].custom_url": value},
                    array_filters=[{"channel.channel_id": cid}]
                )
                SESSIONS.pop(user.id, None)
                from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
                await channel_detail(proxy, cid)
            elif step == "premium_text":
                if len(value) > 4000: raise ValueError("Premium text must be 4000 characters or fewer.")
                await update_settings({"premium_text": value}); SESSIONS.pop(user.id, None); from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k)); await premium_text_menu(proxy, sc("Premium text saved."))
            elif step == "screenshot_username":
                username = value.lstrip("@").strip()
                if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username): raise ValueError("Send a valid Telegram username.")
                await update_settings({"screenshot_username": username}); SESSIONS.pop(user.id, None); from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k)); await screenshot_menu(proxy, sc("Username saved."))
            if step == "f_shortner_domain":
                if len(value) > 255 or " " in value: raise ValueError("Send a valid domain name.")
                session.update({"step": "f_shortner_api", "domain": value})
                await client.edit_message(session["chat_id"], session["message_id"], sc("Send the API key for Shortner {}.").format(int(session.get("shortner_index", 0)) + 1),
                    buttons=[[Button.inline(sc("Cancel"), ("st:fshortner:item:" + str(session.get("shortner_index", 0))).encode())]])
            elif step == "f_shortner_api":
                domain = session["domain"]; index = int(session.get("shortner_index", -1)); items = await get_f_shortners()
                if not 0 <= index < len(items): raise ValueError("The selected shortner no longer exists.")
                bot = await client.get_me(); test_url = "https://t.me/{}?start=fshortner_test".format(bot.username)
                short_url = await shorten_url(domain, value, test_url)
                items[index]["domain"] = domain; items[index]["api"] = value
                await update_settings({"f_shortners": items}); SESSIONS.pop(user.id, None)
                await f_shortner_detail_proxy(client, session, sc("Shortner test successful.") + "\n" + short_url)
            elif step == "f_shortner_tutorial_url":
                parsed = urllib.parse.urlparse(value)
                if parsed.scheme not in ("http", "https") or not parsed.netloc: raise ValueError("Send a valid http(s) tutorial URL.")
                items = await get_f_shortners(); index = int(session.get("shortner_index", -1))
                if not 0 <= index < len(items): raise ValueError("The selected shortner no longer exists.")
                items[index]["tutorial_url"] = value; items[index]["tutorial_enabled"] = True
                await update_settings({"f_shortners": items}); SESSIONS.pop(user.id, None)
                await f_shortner_detail_proxy(client, session, sc("Tutorial URL saved and enabled."))
            elif step in ("f_min_verify_time", "f_max_verify_time"):
                seconds = int(value)
                if seconds < 1 or seconds > 2592000:
                    raise ValueError("Enter a value between 1 and 2592000 seconds.")
                settings = await get_settings()
                minimum = seconds if step == "f_min_verify_time" else int(settings.get("f_min_verify_time", 5))
                maximum = seconds if step == "f_max_verify_time" else int(settings.get("f_max_verify_time", 3600))
                if minimum >= maximum:
                    raise ValueError("Minimum verification time must be less than maximum time.")
                await update_settings({step: seconds})
                SESSIONS.pop(user.id, None)
                await f_verify_menu_proxy(client, session)
            elif step == "shortner_domain":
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
                    sc("Channel verified.\nName: {}\nID: {}\nSelect a mode:").format(title, cid),
                    buttons=[
                        [Button.inline(sc("Force Sub"), ("st:newmode:force_sub:" + str(cid)).encode())],
                        [Button.inline(sc("Request to Join"), ("st:newmode:request_to_join:" + str(cid)).encode())],
                        [Button.inline(sc("Cancel"), b"st:cancel")]])
            elif step == "add_admin":
                if not value.isdigit():
                    raise ValueError("Send a numeric user ID.")
                target_id = int(value)
                target = await get_user(target_id)
                if not target:
                    raise ValueError("User not found. The user must send /start to the bot first.")
                if target_id == OWNER_ID:
                    raise ValueError("The owner is already an admin.")
                await add_admin(target_id)
                SESSIONS.pop(user.id, None)
                items = await list_admins()
                body = sc("Admins") + "\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or sc("No admins."))
                await client.edit_message(session["chat_id"], session["message_id"], sc("✅ Admin added.") + "\n\n" + body,
                    buttons=[[Button.inline(sc("Add"), b"st:adminadd"), Button.inline(sc("Remove"), b"st:adminremove")],
                             [Button.inline(sc("Back"), b"st:home")]])
            elif step == "remove_admin":
                if not value.isdigit():
                    raise ValueError("Send a numeric user ID.")
                target_id = int(value)
                if target_id == OWNER_ID:
                    raise ValueError("The owner cannot be removed.")
                await remove_admin(target_id)
                SESSIONS.pop(user.id, None)
                items = await list_admins()
                body = sc("Admins") + "\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or sc("No admins."))
                await client.edit_message(session["chat_id"], session["message_id"], sc("✅ Admin removed.") + "\n\n" + body,
                    buttons=[[Button.inline(sc("Add"), b"st:adminadd"), Button.inline(sc("Remove"), b"st:adminremove")],
                             [Button.inline(sc("Back"), b"st:home")]])
            elif step == "auto":
                seconds = int(value)
                if seconds < 0 or seconds > 604800:
                    raise ValueError("Enter a value between 0 and 604800 seconds.")
                await update_settings({"auto_delete": seconds})
                SESSIONS.pop(user.id, None)
                from types import SimpleNamespace
                proxy = SimpleNamespace(edit=lambda *a, **k: client.edit_message(session["chat_id"], session["message_id"], *a, **k))
                await auto_delete_menu(proxy)
            elif step == "caption":
                if len(value) > 900:
                    raise ValueError("Keep the caption template under 900 characters.")
                if re.search(r"\{(?!caption\}|filename\}|file_size\})", value):
                    raise ValueError("Allowed variables: {caption}, {filename}, {file_size}.")
                await update_settings({"custom_caption": value})
                SESSIONS.pop(user.id, None)
                await client.edit_message(session["chat_id"], session["message_id"], sc("✅ Custom caption updated."),
                    buttons=[[Button.inline(sc("Back to Settings"), b"st:home")]])
        except Exception as exc:
            await event.respond(sc("❌ {}").format(sc(str(exc))))

    client.add_event_handler(input_handler, events.NewMessage(incoming=True))

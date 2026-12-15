"""Interactive owner/admin settings panel."""
import re
from telethon import Button, events
from telethon.tl.types import PeerChannel
from telethon.tl.functions.messages import ExportChatInviteRequest
from config import OWNER_ID
from db import get_user, get_settings, update_settings, add_admin, remove_admin, list_admins, add_force_sub, remove_force_sub, list_force_sub

SESSIONS = {}

async def allowed(uid):
    if uid == OWNER_ID:
        return True
    user = await get_user(uid)
    return bool(user and user.get("role") == "admin")

async def main(event):
    s = await get_settings()
    await event.edit("⚙️ Bot Settings\n\nAuto Delete: {} seconds\nCustom Caption: {}\nForce Sub Channels: {}".format(
        s.get("auto_delete", 0), s.get("custom_caption", "{caption}"), len(s.get("force_sub", []))),
        buttons=[
            [Button.inline("Force Sub", b"st:fs"), Button.inline("Admins", b"st:admins")],
            [Button.inline("Auto Delete", b"st:auto"), Button.inline("Caption", b"st:caption")]])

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

def register(client):
    @client.on(events.NewMessage(pattern=r"^/settings(?:@\w+)?$"))
    async def command(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.respond("❌ Ye command sirf owner aur registered admins ke liye hai.")
        settings = await get_settings()
        await event.respond("⚙️ Bot Settings\n\nAuto Delete: {} seconds\nCustom Caption: {}\nForce Sub Channels: {}".format(
            settings.get("auto_delete", 0), settings.get("custom_caption", "{caption}"), len(settings.get("force_sub", []))),
            buttons=[
                [Button.inline("Force Sub", b"st:fs"), Button.inline("Admins", b"st:admins")],
                [Button.inline("Auto Delete", b"st:auto"), Button.inline("Caption", b"st:caption")]])

    @client.on(events.CallbackQuery(pattern=rb"^st:"))
    async def callback(event):
        user = await event.get_sender()
        if not await allowed(user.id):
            return await event.answer("Access denied", alert=True)
        data = event.data.decode()
        if data == "st:home":
            SESSIONS.pop(user.id, None)
            await main(event)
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
            await event.edit("✅ Channel added.\nName: {}\nID: {}\nMode: {}".format(session["title"], cid, mode),
                buttons=[[Button.inline("Channel list", b"st:fs"), Button.inline("Settings", b"st:home")]])

    async def input_handler(event):
        if not event.is_private:
            return
        user = await event.get_sender()
        session = SESSIONS.get(user.id)
        if not session or not await allowed(user.id):
            raise events.Continue
        value = (event.raw_text or "").strip()
        if not value or value.startswith("/"):
            return
        try:
            step = session["step"]
            if step == "channel":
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

"""Interactive owner/admin settings panel."""
import re
from telethon import Button, events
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
    await event.edit(
        "⚙️ Bot Settings\n\nAuto Delete: {} seconds\nCustom Caption: {}\nForce Sub Channels: {}".format(
            s.get("auto_delete", 0), s.get("custom_caption", "{caption}"), len(s.get("force_sub", []))),
        buttons=[
            [Button.inline("Force Sub", b"st:fs"), Button.inline("Admins", b"st:admins")],
            [Button.inline("Auto Delete", b"st:auto"), Button.inline("Caption", b"st:caption")],
        ])

async def channels(event):
    items = await list_force_sub()
    text = "Force Sub Channels\n\n" + ("\n".join(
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
    await event.edit(text, buttons=buttons)

async def channel_detail(event, cid):
    c = next((x for x in await list_force_sub() if str(x["channel_id"]) == str(cid)), None)
    if not c:
        return await channels(event)
    await event.edit("Channel: {}\nID: {}\nMode: {}".format(c.get("title"), cid, c.get("mode", "force_sub")),
        buttons=[
            [Button.inline("Change Mode", ("st:mode:" + str(cid)).encode()), Button.inline("Delete", ("st:del:" + str(cid)).encode())],
            [Button.inline("Back", b"st:fs")]])

async def admins(event):
    items = await list_admins()
    body = "Admins\n\n" + ("\n".join("{} — {}".format(x["user_id"], x.get("first_name") or x.get("username") or "User") for x in items) or "No admins.")
    await event.edit(body, buttons=[
        [Button.inline("Add", b"st:adminadd"), Button.inline("Remove", b"st:adminremove")],
        [Button.inline("Back", b"st:home")]])

def register(client):
    @client.on(events.NewMessage(pattern=r"^/settings(?:@\w+)?$"))
    async def command(event):
        if not event.is_private:
            return
        u = await event.get_sender()
        if not await allowed(u.id):
            return await event.respond("Only owner and registered admins can use /settings.")
        s = await get_settings()
        await event.respond("⚙️ Bot Settings\n\nAuto Delete: {} seconds\nCustom Caption: {}\nForce Sub Channels: {}".format(
            s.get("auto_delete", 0), s.get("custom_caption", "{caption}"), len(s.get("force_sub", []))),
            buttons=[
                [Button.inline("Force Sub", b"st:fs"), Button.inline("Admins", b"st:admins")],
                [Button.inline("Auto Delete", b"st:auto"), Button.inline("Caption", b"st:caption")]])

    @client.on(events.CallbackQuery(pattern=rb"^st:"))
    async def callback(event):
        u = await event.get_sender()
        if not await allowed(u.id):
            return await event.answer("Access denied", alert=True)
        d = event.data.decode()
        if d == "st:home":
            SESSIONS.pop(u.id, None); await main(event)
        elif d == "st:fs":
            await channels(event)
        elif d.startswith("st:ch:"):
            await channel_detail(event, d.split(":")[2])
        elif d == "st:chadd":
            SESSIONS[u.id] = {"step":"channel"}
            await event.edit("Channel ID ya @username bhejo.", buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif d.startswith("st:mode:"):
            cid = d.split(":")[2]
            await event.edit("Select channel mode:", buttons=[
                [Button.inline("Force Sub", ("st:setmode:force_sub:" + cid).encode())],
                [Button.inline("Request to Join", ("st:setmode:request_to_join:" + cid).encode())],
                [Button.inline("Back", ("st:ch:" + cid).encode())]])
        elif d.startswith("st:setmode:"):
            _, _, mode, cid = d.split(":", 3)
            await update_settings({"force_sub.$[ch].mode": mode}, array_filters=[{"ch.channel_id": int(cid)}])
            await channel_detail(event, cid)
        elif d.startswith("st:del:"):
            await remove_force_sub(int(d.split(":")[2]))
            await event.edit("Channel deleted.", buttons=[[Button.inline("Back", b"st:fs")]])
        elif d == "st:admins":
            await admins(event)
        elif d in ("st:adminadd", "st:adminremove"):
            SESSIONS[u.id] = {"step": "add_admin" if d.endswith("add") else "remove_admin"}
            await event.edit("User ID bhejo.", buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif d in ("st:auto", "st:caption"):
            SESSIONS[u.id] = {"step": "auto" if d == "st:auto" else "caption"}
            s = await get_settings()
            prompt = "Auto delete seconds bhejo (0 = off)." if d == "st:auto" else "Caption template bhejo. Variables: {caption}, {filename}, {file_size}\nCurrent: " + s.get("custom_caption", "{caption}")
            await event.edit(prompt, buttons=[[Button.inline("Cancel", b"st:cancel")]])
        elif d == "st:cancel":
            SESSIONS.pop(u.id, None); await main(event)

    @client.on(events.NewMessage(incoming=True))
    async def input_handler(event):
        if not event.is_private:
            return
        u = await event.get_sender()
        sess = SESSIONS.get(u.id)
        if not sess or not await allowed(u.id):
            return
        value = (event.raw_text or "").strip()
        if not value or value.startswith("/"):
            return
        try:
            step = sess["step"]
            if step == "channel":
                entity = await client.get_entity(value)
                await client.get_permissions(entity, await client.get_me())
                cid = int(entity.id)
                title = getattr(entity, "title", None) or getattr(entity, "username", None) or str(cid)
                SESSIONS[u.id] = {"step":"channel_mode", "channel_id":cid, "title":title}
                await client.edit_message(event.chat_id, sess.get("message_id", 0), "Select mode for {} ({})".format(title, cid),
                    buttons=[[Button.inline("Force Sub", ("st:newmode:force_sub:" + str(cid)).encode())],
                             [Button.inline("Request to Join", ("st:newmode:request_to_join:" + str(cid)).encode())],
                             [Button.inline("Cancel", b"st:cancel")]])
            elif step == "add_admin":
                if not value.isdigit(): raise ValueError("Numeric user ID required.")
                uid = int(value)
                target = await get_user(uid)
                if not target: raise ValueError("User not found. User must /start the bot first.")
                if uid == OWNER_ID: raise ValueError("Owner already has full access.")
                await add_admin(uid)
                SESSIONS.pop(u.id, None)
                await event.respond("Admin added.")
            elif step == "remove_admin":
                if not value.isdigit(): raise ValueError("Numeric user ID required.")
                uid = int(value)
                if uid == OWNER_ID: raise ValueError("Cannot remove owner.")
                await remove_admin(uid)
                SESSIONS.pop(u.id, None)
                await event.respond("Admin removed.")
            elif step == "auto":
                seconds = int(value)
                if seconds < 0 or seconds > 604800: raise ValueError("Enter 0 to 604800 seconds.")
                await update_settings({"auto_delete":seconds})
                SESSIONS.pop(u.id, None)
                await event.respond("Auto delete updated to {} seconds.".format(seconds), buttons=[[Button.inline("Back to settings", b"st:home")]])
            elif step == "caption":
                if len(value) > 900: raise ValueError("Caption too long.")
                if re.search(r"\{(?!caption\}|filename\}|file_size\})", value): raise ValueError("Unknown caption variable.")
                await update_settings({"custom_caption":value})
                SESSIONS.pop(u.id, None)
                await event.respond("Caption updated.", buttons=[[Button.inline("Back to settings", b"st:home")]])
        except Exception as exc:
            await event.respond("Error: {}".format(exc))

    @client.on(events.CallbackQuery(pattern=rb"^st:newmode:"))
    async def newmode(event):
        u = await event.get_sender()
        if not await allowed(u.id): return await event.answer("Access denied", alert=True)
        _, _, mode, cid = event.data.decode().split(":", 3)
        sess = SESSIONS.get(u.id)
        if not sess or sess.get("step") != "channel_mode": return
        await add_force_sub(int(cid), sess["title"], mode)
        SESSIONS.pop(u.id, None)
        await event.edit("Channel added: {}\nID: {}\nMode: {}".format(sess["title"], cid, mode),
            buttons=[[Button.inline("Channel list", b"st:fs"), Button.inline("Settings", b"st:home")]])

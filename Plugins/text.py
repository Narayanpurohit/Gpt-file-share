"""Text helpers for consistent bot-facing small-cap English copy."""
SMALL_CAPS = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀsᴛᴜᴠᴡxʏᴢ")

def sc(value):
    return str(value).lower().translate(SMALL_CAPS)

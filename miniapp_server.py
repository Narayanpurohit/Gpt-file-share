"""Small authenticated HTTP server for the Telegram Mini App."""
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl

from pymongo import MongoClient
from config import BOT_TOKEN, DB_NAME, MONGO_URI

HOST = "127.0.0.1"
PORT = int(os.getenv("MINI_APP_PORT", "8765"))
MAX_BODY = 16384
APP_ROOT = Path(__file__).resolve().parent / "miniapp"
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("miniapp")
mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, tz_aware=True)
users = mongo[DB_NAME]["users"]


def _json(handler, status, payload):
    body = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(body)


def _telegram_user(init_data):
    if not isinstance(init_data, str) or not init_data or len(init_data) > MAX_BODY:
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
        values = dict(pairs)
        received_hash = values.pop("hash", "")
        auth_date = int(values.get("auth_date", "0"))
        if not received_hash or len(received_hash) != 64:
            return None
        check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
        expected_hash = hmac.new(secret_key, check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected_hash, received_hash):
            return None
        now = int(time.time())
        if auth_date > now + 60 or now - auth_date > 86400:
            return None
        user = json.loads(values.get("user", "{}"))
        user_id = int(user.get("id", 0))
        return user if user_id > 0 else None
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def _as_utc(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _status(expiry, now):
    expiry = _as_utc(expiry)
    active = bool(expiry and expiry > now)
    return {
        "active": active,
        "expires_at": expiry.isoformat() if expiry else None,
        "remaining_seconds": max(0, int((expiry - now).total_seconds())) if active else 0,
    }


class MiniAppHandler(BaseHTTPRequestHandler):
    server_version = "MiniApp/1.0"

    def log_message(self, fmt, *args):
        logger.info("%s - %s", self.address_string(), fmt % args)

    def do_GET(self):
        if self.path == "/healthz":
            return _json(self, 200, {"ok": True})
        if self.path not in ("/", "/index.html"):
            return _json(self, 404, {"error": "Not found"})
        try:
            body = (APP_ROOT / "index.html").read_bytes()
        except OSError:
            return _json(self, 500, {"error": "Mini App page unavailable"})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/status":
            return _json(self, 404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return _json(self, 400, {"error": "Invalid request"})
        if length < 1 or length > MAX_BODY:
            return _json(self, 413, {"error": "Invalid request size"})
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _json(self, 400, {"error": "Invalid request"})
        user = _telegram_user(payload.get("initData") if isinstance(payload, dict) else None)
        if not user:
            return _json(self, 401, {"error": "Telegram authentication failed. Reopen the Mini App from Telegram."})
        try:
            record = users.find_one(
                {"user_id": int(user["id"])},
                {"premium_until": 1, "verified_until": 1, "_id": 0},
            ) or {}
            now = datetime.now(timezone.utc)
            return _json(self, 200, {
                "name": str(user.get("first_name") or "Telegram user")[:64],
                "premium": _status(record.get("premium_until"), now),
                "verification": _status(record.get("verified_until"), now),
            })
        except Exception:
            logger.exception("Mini App status lookup failed")
            return _json(self, 503, {"error": "Status is temporarily unavailable. Please try again."})


if __name__ == "__main__":
    mongo.admin.command("ping")
    logger.info("Mini App server listening on %s:%s", HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), MiniAppHandler).serve_forever()

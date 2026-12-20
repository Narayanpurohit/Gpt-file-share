"""Authenticated Telegram Mini App API with AdsGram rewarded verification."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, parse_qs, urlsplit

from pymongo import MongoClient
from config import BOT_TOKEN, DB_NAME, MONGO_URI

HOST = "127.0.0.1"
PORT = int(os.getenv("MINI_APP_PORT", "8765"))
MAX_BODY = 16384
AD_BLOCK_ID = "66811"
AD_SESSION_TTL = timedelta(minutes=15)
AD_MIN_SESSION_AGE = timedelta(seconds=5)
AD_REWARD_COOLDOWN = timedelta(seconds=60)
APP_ROOT = Path(__file__).resolve().parent / "miniapp"
logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
logger = logging.getLogger("miniapp")
mongo = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, tz_aware=True)
database = mongo[DB_NAME]
users = database["users"]
settings_collection = database["settings"]
ad_sessions = database["miniapp_ad_sessions"]
ad_sessions.create_index("session_id", unique=True)
ad_sessions.create_index("expires_at", expireAfterSeconds=0)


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
        return user if int(user.get("id", 0)) > 0 else None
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


def _account_state(user_id, telegram_user=None):
    now = datetime.now(timezone.utc)
    settings = settings_collection.find_one({"_id": "global"}) or {}
    record = users.find_one(
        {"user_id": int(user_id)},
        {"premium_until": 1, "verified_until": 1, "adsgram_rewarded_at": 1, "_id": 0},
    ) or {}
    premium = _status(record.get("premium_until"), now)
    verification = _status(record.get("verified_until"), now)
    enabled = bool(settings.get("token_verification", False))
    verify_time = max(1, int(settings.get("verify_time", 86400) or 86400))
    cooldown_until = _as_utc(record.get("adsgram_rewarded_at"))
    cooldown = bool(cooldown_until and cooldown_until + AD_REWARD_COOLDOWN > now)
    return {
        "name": str((telegram_user or {}).get("first_name") or "Telegram user")[:64],
        "premium": premium,
        "verification": verification,
        "token_verification_enabled": enabled,
        "verify_time_seconds": verify_time,
        "can_watch_ad": enabled and not premium["active"] and not verification["active"] and not cooldown,
        "ad_cooldown": cooldown,
    }


def _read_payload(handler):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError:
        return None, (400, "Invalid request")
    if length < 1 or length > MAX_BODY:
        return None, (413, "Invalid request size")
    try:
        payload = json.loads(handler.rfile.read(length))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, (400, "Invalid request")
    return (payload, None) if isinstance(payload, dict) else (None, (400, "Invalid request"))


class MiniAppHandler(BaseHTTPRequestHandler):
    server_version = "MiniApp/1.1"

    def log_message(self, fmt, *args):
        logger.info("%s - %s", self.address_string(), fmt % args)

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/healthz":
            return _json(self, 200, {"ok": True})
        if parsed.path == "/api/reward":
            # AdsGram's documented Reward URL callback has no documented signature.
            # Record it for diagnostics only; never grant verification from this GET.
            params = parse_qs(parsed.query)
            raw_user_id = (params.get("userid") or [""])[0]
            if raw_user_id.isdigit() and int(raw_user_id) > 0:
                logger.info("AdsGram reward callback received for Telegram user %s", raw_user_id)
                return _json(self, 200, {"ok": True})
            return _json(self, 400, {"error": "Invalid user ID"})
        if parsed.path not in ("/", "/verify", "/index.html"):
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
        routes = {"/api/status", "/api/ad-session", "/api/reward-complete"}
        if self.path not in routes:
            return _json(self, 404, {"error": "Not found"})
        payload, error = _read_payload(self)
        if error:
            return _json(self, error[0], {"error": error[1]})
        telegram_user = _telegram_user(payload.get("initData"))
        if not telegram_user:
            return _json(self, 401, {"error": "Telegram authentication failed. Reopen the Mini App from Telegram."})
        user_id = int(telegram_user["id"])

        try:
            if self.path == "/api/status":
                return _json(self, 200, _account_state(user_id, telegram_user))

            if self.path == "/api/ad-session":
                state = _account_state(user_id, telegram_user)
                if not state["token_verification_enabled"]:
                    return _json(self, 403, {"error": "Token verification is currently disabled."})
                if state["premium"]["active"]:
                    return _json(self, 403, {"error": "Premium is active. No ad verification is required."})
                if state["verification"]["active"]:
                    return _json(self, 409, {"error": "Your account is already verified."})
                if state["ad_cooldown"]:
                    return _json(self, 429, {"error": "Please wait before watching another rewarded ad."})
                now = datetime.now(timezone.utc)
                ad_sessions.delete_many({"user_id": user_id, "status": "pending", "expires_at": {"$lte": now}})
                existing = ad_sessions.find_one({"user_id": user_id, "status": "pending", "expires_at": {"$gt": now}})
                if existing:
                    return _json(self, 409, {"error": "A rewarded ad session is already active. Please finish it or wait for it to expire."})
                session_id = secrets.token_urlsafe(32)
                ad_sessions.insert_one({
                    "session_id": session_id,
                    "user_id": user_id,
                    "status": "pending",
                    "created_at": now,
                    "expires_at": now + AD_SESSION_TTL,
                })
                return _json(self, 200, {"session_id": session_id, "block_id": AD_BLOCK_ID})

            session_id = payload.get("sessionId")
            if not isinstance(session_id, str) or not (20 <= len(session_id) <= 128):
                return _json(self, 400, {"error": "Invalid rewarded ad session."})
            now = datetime.now(timezone.utc)
            session = ad_sessions.find_one_and_update(
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "status": "pending",
                    "created_at": {"$lte": now - AD_MIN_SESSION_AGE},
                    "expires_at": {"$gt": now},
                },
                {"$set": {"status": "consumed", "consumed_at": now}},
            )
            if not session:
                return _json(self, 409, {"error": "Rewarded ad session expired or already used. Please try again."})

            settings = settings_collection.find_one({"_id": "global"}) or {}
            if not settings.get("token_verification", False):
                return _json(self, 403, {"error": "Token verification is currently disabled."})
            verify_time = max(1, int(settings.get("verify_time", 86400) or 86400))
            users.update_one({"user_id": user_id}, {"$setOnInsert": {"user_id": user_id}}, upsert=True)
            eligibility = {
                "user_id": user_id,
                "$and": [
                    {"$or": [{"premium_until": {"$exists": False}}, {"premium_until": None}, {"premium_until": {"$lte": now}}]},
                    {"$or": [{"verified_until": {"$exists": False}}, {"verified_until": None}, {"verified_until": {"$lte": now}}]},
                    {"$or": [{"adsgram_rewarded_at": {"$exists": False}}, {"adsgram_rewarded_at": {"$lte": now - AD_REWARD_COOLDOWN}}]},
                ],
            }
            expiry = now + timedelta(seconds=verify_time)
            result = users.update_one(eligibility, {"$set": {"verified_until": expiry, "adsgram_rewarded_at": now}})
            if not result.modified_count:
                return _json(self, 409, {"error": "Your account status changed. Refresh the Mini App and try again."})
            logger.info("AdsGram reward applied: user=%s duration=%s", user_id, verify_time)
            return _json(self, 200, {
                "ok": True,
                "verification": _status(expiry, now),
                "message": "Reward completed. Your account is now verified.",
            })
        except Exception:
            logger.exception("Mini App API request failed: %s", self.path)
            return _json(self, 503, {"error": "The service is temporarily unavailable. Please try again."})


if __name__ == "__main__":
    mongo.admin.command("ping")
    logger.info("Mini App server listening on %s:%s", HOST, PORT)
    ThreadingHTTPServer((HOST, PORT), MiniAppHandler).serve_forever()

"""Application configuration loaded from environment variables / .env file."""
import os

from dotenv import load_dotenv

load_dotenv()


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


API_ID = int(os.getenv("API_ID", "0"))
API_HASH = os.getenv("API_HASH", "")
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
MONGO_URI = os.getenv("MONGO_URI", "")
DB_NAME = os.getenv("DB_NAME", "gpt_file_share")

# Caption placeholders: {caption}, {filename}, and {file_size}.
CUSTOM_CAPTION = os.getenv("CUSTOM_CAPTION", "{caption}")
AUTO_DELETE = max(0, int(os.getenv("AUTO_DELETE", "0")))
try:
    OWNER_ID = int(os.getenv("OWNER_ID", "0"))
except ValueError:
    OWNER_ID = 0
PUBLIC_BOT = _env_bool("PUBLIC_BOT", True)
PROTECT_CONTENT = _env_bool("PROTECT_CONTENT", False)


def is_command_user_allowed(user_id: int) -> bool:
    """Return whether a user may create links/batches under the current access mode."""
    return PUBLIC_BOT or (OWNER_ID > 0 and user_id == OWNER_ID)


def validate_config() -> None:
    """Fail early with a clear message when required credentials are missing."""
    missing = []
    if not API_ID:
        missing.append("API_ID")
    if not API_HASH:
        missing.append("API_HASH")
    if not BOT_TOKEN:
        missing.append("BOT_TOKEN")
    if not MONGO_URI:
        missing.append("MONGO_URI")

    if missing:
        raise RuntimeError(
            "Missing required configuration: "
            + ", ".join(missing)
            + ". Add them to your .env file (see .env.example)."
        )

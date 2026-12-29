"""Entry point `fa-coach2` (the Telegram adapter and scheduler come in ticket 07)."""

from .config import Settings
from .db import Database


def main() -> None:
    settings = Settings.from_env()
    Database(settings.db_path)
    raise SystemExit("fa-coach2: database ready; the bot itself is not built yet")

from dataclasses import dataclass
import os
from pathlib import Path
import tomllib


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    database_url: str
    log_level: str
    privacy_policy_url: str | None


def load_settings(path: Path) -> Settings:
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    bot = data.get("bot", {})
    database = data.get("database", {})
    logging = data.get("logging", {})
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", bot.get("token", "")),
        database_url=os.getenv("DATABASE_URL", database.get("url", "")),
        log_level=os.getenv("LOG_LEVEL", logging.get("level", "INFO")),
        privacy_policy_url=os.getenv("PRIVACY_POLICY_URL", bot.get("privacy_policy_url")) or None,
    )

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_int(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"Переменная {name} должна быть числом, сейчас: {raw!r}") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on", "да", "y"}


@dataclass(frozen=True)
class Settings:
    bot_token: str
    api_id: int
    api_hash: str
    owner_id: int
    data_dir: Path
    session_path: Path
    db_path: Path
    media_dir: Path
    cache_days: int
    max_media_mb: int
    download_media: bool
    notify_ttl: bool
    log_level: str

    @property
    def api_configured(self) -> bool:
        return bool(self.api_id and self.api_hash)


def _load() -> Settings:
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    api_id = _env_int("API_ID", 0)
    api_hash = os.getenv("API_HASH", "").strip()

    if not bot_token:
        raise SystemExit(
            "Не заполнен BOT_TOKEN в .env.\n"
            "Токен бота берётся у @BotFather (/mybots → ваш бот → API Token)."
        )

    data_dir = BASE_DIR / "data"
    return Settings(
        bot_token=bot_token,
        api_id=api_id,
        api_hash=api_hash,
        owner_id=_env_int("OWNER_ID", 0),
        data_dir=data_dir,
        session_path=data_dir / "userbot",
        db_path=data_dir / "app.db",
        media_dir=data_dir / "media",
        cache_days=max(1, _env_int("CACHE_DAYS", 7)),
        max_media_mb=max(1, _env_int("MAX_MEDIA_MB", 20)),
        download_media=_env_bool("DOWNLOAD_MEDIA", True),
        notify_ttl=_env_bool("NOTIFY_TTL", True),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


settings = _load()

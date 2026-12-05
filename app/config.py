from __future__ import annotations

import os
import re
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


def _env_ids(*names: str) -> frozenset[int]:
    ids: set[int] = set()
    for name in names:
        for part in re.split(r"[,\s]+", os.getenv(name, "").strip()):
            if re.fullmatch(r"-?\d+", part):
                ids.add(int(part))
    return frozenset(ids)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    api_id: int
    api_hash: str
    admin_ids: frozenset[int]
    max_accounts_per_user: int
    data_dir: Path
    db_path: Path
    media_dir: Path
    secret_key_path: Path
    session_secret: str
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
        # ADMIN_IDS — список Telegram ID через запятую. OWNER_ID оставлен для совместимости.
        admin_ids=_env_ids("ADMIN_IDS", "OWNER_ID"),
        max_accounts_per_user=max(1, _env_int("MAX_ACCOUNTS_PER_USER", 5)),
        data_dir=data_dir,
        db_path=data_dir / "app.db",
        media_dir=data_dir / "media",
        secret_key_path=data_dir / "secret.key",
        session_secret=os.getenv("SESSION_SECRET", "").strip(),
        cache_days=max(1, _env_int("CACHE_DAYS", 7)),
        max_media_mb=max(1, _env_int("MAX_MEDIA_MB", 20)),
        download_media=_env_bool("DOWNLOAD_MEDIA", True),
        notify_ttl=_env_bool("NOTIFY_TTL", True),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


settings = _load()

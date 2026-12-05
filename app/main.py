from __future__ import annotations

import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from . import db
from .bot import build_router
from .config import settings
from .notifier import Notifier
from .userbot import Userbot

log = logging.getLogger(__name__)


def setup_logging() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)

    # В pythonw.exe (запуск без консоли) sys.stderr == None — StreamHandler
    # в таком процессе работать не будет, поэтому проверяем.
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    try:
        handlers.append(
            RotatingFileHandler(
                settings.data_dir / "bot.log",
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
        )
    except OSError:
        pass
    if not handlers:
        handlers.append(logging.NullHandler())

    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        handlers=handlers,
    )
    logging.getLogger("telethon").setLevel(logging.WARNING)
    logging.getLogger("aiogram").setLevel(logging.INFO)


async def _cache_cleaner() -> None:
    while True:
        try:
            files = await db.prune(settings.cache_days)
            for file_path in files:
                try:
                    Path(file_path).unlink(missing_ok=True)
                except OSError:
                    pass
            if files:
                log.info("Очистка кэша: удалено файлов %d", len(files))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Ошибка очистки кэша")
        await asyncio.sleep(6 * 3600)


async def main() -> None:
    setup_logging()
    log.info("Запуск Telegram Deleted Saver")

    settings.media_dir.mkdir(parents=True, exist_ok=True)
    await db.init_db(settings.db_path)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview_is_disabled=True,
        ),
    )
    notifier = Notifier(bot)

    owner = settings.owner_id
    if not owner:
        raw = await db.get_setting("owner_id")
        owner = int(raw) if raw and raw.isdigit() else 0
    notifier.owner_id = owner

    userbot = Userbot(notifier)
    if settings.api_configured:
        try:
            await userbot.ensure_ready()
        except Exception:
            log.exception("Не удалось подключиться к Telegram при старте, продолжаю работу")
    else:
        log.warning("API_ID/API_HASH не заданы — вход в аккаунт недоступен")

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(build_router())
    dp["userbot"] = userbot
    dp["notifier"] = notifier

    tasks = [
        asyncio.create_task(
            dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types()),
            name="aiogram-polling",
        ),
        asyncio.create_task(userbot.supervisor(), name="telethon-supervisor"),
        asyncio.create_task(_cache_cleaner(), name="cache-cleaner"),
    ]

    log.info(
        "Бот запущен. Владелец: %s. API настроен: %s",
        owner or "будет назначен при входе",
        "да" if settings.api_configured else "нет",
    )

    try:
        await tasks[0]
    finally:
        for task in tasks[1:]:
            task.cancel()
        await asyncio.gather(*tasks[1:], return_exceptions=True)
        await userbot.close()
        await db.close()
        await bot.session.close()
        log.info("Остановлено")

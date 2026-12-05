from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from .bot import build_router
from .config import settings
from .core import setup_logging
from .notifications import Notifier
from .storage import database as db
from .telegram import AccountManager

log = logging.getLogger(__name__)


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
    started_at = time.time()
    setup_logging()
    log.info("Запуск Telegram Deleted Saver (мультиаккаунт)")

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
    manager = AccountManager(bot, notifier)

    if settings.api_configured:
        await manager.start()
    else:
        log.warning("API_ID/API_HASH не заданы — привязка аккаунтов недоступна")

    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(build_router())
    dp["manager"] = manager
    dp["notifier"] = notifier
    dp["started_at"] = started_at

    tasks = [
        asyncio.create_task(
            dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types()),
            name="aiogram-polling",
        ),
        asyncio.create_task(manager.supervisor(), name="accounts-supervisor"),
        asyncio.create_task(_cache_cleaner(), name="cache-cleaner"),
    ]

    log.info(
        "Бот запущен. Админов: %d. API настроен: %s. Аккаунтов активно: %d",
        len(settings.admin_ids),
        "да" if settings.api_configured else "нет",
        await db.count_active_accounts(),
    )

    try:
        await tasks[0]
    finally:
        for task in tasks[1:]:
            task.cancel()
        await asyncio.gather(*tasks[1:], return_exceptions=True)
        await manager.close_all()
        await db.close()
        await bot.session.close()
        log.info("Остановлено")

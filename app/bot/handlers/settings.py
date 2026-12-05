from __future__ import annotations

import logging
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from ...config import settings
from ...storage import database as db
from ..keyboards import settings_kb
from ..render import edit
from ..views import settings_text

log = logging.getLogger(__name__)
router = Router(name="settings")

TOGGLE_DEFAULTS = {
    "download_media": settings.download_media,
    "notify_ttl": settings.notify_ttl,
    "notify_own": False,
}


async def _values(user_id: int) -> tuple[bool, bool, bool]:
    return (
        await db.get_user_bool(user_id, "download_media", settings.download_media),
        await db.get_user_bool(user_id, "notify_ttl", settings.notify_ttl),
        await db.get_user_bool(user_id, "notify_own", False),
    )


async def _view(user_id: int) -> tuple[str, object]:
    download, notify_ttl, notify_own = await _values(user_id)
    return (
        settings_text(download, notify_ttl, notify_own),
        settings_kb(download, notify_ttl, notify_own),
    )


@router.message(Command("settings"))
async def cmd_settings(message: Message) -> None:
    text, keyboard = await _view(message.from_user.id)
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(F.data == "settings")
async def cb_settings(callback: CallbackQuery) -> None:
    text, keyboard = await _view(callback.from_user.id)
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("toggle:"))
async def cb_toggle(callback: CallbackQuery) -> None:
    key = (callback.data or "").split(":", 1)[1]
    if key not in TOGGLE_DEFAULTS:
        await callback.answer("Неизвестная настройка", show_alert=True)
        return

    current = await db.get_user_bool(callback.from_user.id, key, TOGGLE_DEFAULTS[key])
    await db.set_user_bool(callback.from_user.id, key, not current)

    text, keyboard = await _view(callback.from_user.id)
    await edit(callback, text, keyboard)
    await callback.answer("Включено" if not current else "Выключено")


@router.callback_query(F.data == "cache_clear")
async def cb_cache_clear(callback: CallbackQuery) -> None:
    files = await db.clear_accounts_cache(callback.from_user.id)
    removed = 0
    for file_path in files:
        try:
            Path(file_path).unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass

    text, keyboard = await _view(callback.from_user.id)
    await edit(callback, text, keyboard)
    await callback.answer(f"Кэш очищен. Удалено файлов: {removed}", show_alert=True)

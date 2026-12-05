from __future__ import annotations

from aiogram.types import CallbackQuery, Message

from ..config import settings
from ..storage import database as db


def is_admin(user_id: int | None) -> bool:
    return bool(user_id) and user_id in settings.admin_ids


async def deny_if_blocked(event: Message | CallbackQuery) -> bool:
    """Возвращает True, если событие нужно прервать."""
    user = event.from_user
    if user is None or is_admin(user.id):
        return False
    if await db.get_user_blocked(user.id):
        if isinstance(event, CallbackQuery):
            await event.answer("⛔ Доступ заблокирован администратором", show_alert=True)
        else:
            await event.answer("⛔ Доступ к боту заблокирован администратором.")
        return True
    return False

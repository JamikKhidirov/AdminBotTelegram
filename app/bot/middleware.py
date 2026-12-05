from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from ..storage import database as db
from .access import is_admin


class UserContextMiddleware(BaseMiddleware):
    """Регистрирует пользователя и блокирует доступ заблокированным."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)

        await db.upsert_user(user.id, user.username, user.first_name)
        admin = is_admin(user.id)
        blocked = False if admin else await db.get_user_blocked(user.id)

        data["is_admin"] = admin
        data["is_blocked"] = blocked

        if blocked:
            if isinstance(event, CallbackQuery):
                await event.answer("⛔ Доступ заблокирован администратором", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("⛔ Доступ к боту заблокирован администратором.")
            return None

        if not admin and await db.get_bot_bool("maintenance", False):
            text = "🛠 Бот на техническом обслуживании. Попробуйте позже."
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
            return None

        return await handler(event, data)

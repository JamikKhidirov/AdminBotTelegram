from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message

from .access import is_admin


class IsAdmin(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery, **kwargs: object) -> bool:
        return event.from_user is not None and is_admin(event.from_user.id)

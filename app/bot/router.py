from __future__ import annotations

from aiogram import Router

from .handlers import account, admin, common, settings
from .middleware import UserContextMiddleware


def build_router() -> Router:
    router = Router(name="root")
    router.message.middleware(UserContextMiddleware())
    router.callback_query.middleware(UserContextMiddleware())

    # Админский роутер первым: у него фильтр IsAdmin, а обычный /admin
    # для остальных обрабатывается в common.
    router.include_router(admin.router)
    router.include_router(common.router)
    router.include_router(account.router)
    router.include_router(settings.router)
    return router

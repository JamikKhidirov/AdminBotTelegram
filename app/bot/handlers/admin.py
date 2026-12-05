from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from ...storage import database as db
from ...telegram.manager import AccountManager
from ..filters import IsAdmin
from ..keyboards import admin_kb, admin_user_kb, admin_users_kb
from ..render import edit
from ..views import admin_home_text, admin_user_text, admin_users_text

log = logging.getLogger(__name__)
router = Router(name="admin")

# Только администраторы из ADMIN_IDS.
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

PAGE_SIZE = 10


async def _home() -> tuple[str, InlineKeyboardMarkup]:
    text = admin_home_text(
        users=await db.count_users(),
        blocked=await db.count_blocked_users(),
        accounts=await db.count_accounts(),
        active=await db.count_active_accounts(),
        stats=await db.stats(),
    )
    return text, admin_kb()


async def _users(page: int) -> tuple[str, InlineKeyboardMarkup]:
    users = await db.list_users(PAGE_SIZE, page * PAGE_SIZE)
    total = await db.count_users()
    has_next = (page + 1) * PAGE_SIZE < total
    return admin_users_text(users, page, total), admin_users_kb(users, page, has_next)


async def _user_view(user_id: int) -> tuple[str | None, InlineKeyboardMarkup | None]:
    user = await db.get_user(user_id)
    if user is None:
        return None, None
    accounts = await db.list_accounts(user_id)
    return admin_user_text(user, accounts), admin_user_kb(user)


async def _apply_block(user_id: int, blocked: bool, manager: AccountManager) -> None:
    await db.set_user_blocked(user_id, blocked)
    if blocked:
        await manager.stop_owner_accounts(user_id)
        log.info("Пользователь %s заблокирован администратором", user_id)
        return

    log.info("Пользователь %s разблокирован администратором", user_id)
    for account in await db.list_accounts(user_id):
        if account.is_active:
            try:
                await manager.start_account(account)
            except Exception:
                log.exception(
                    "Не удалось запустить аккаунт %s после разблокировки", account.id
                )


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, command: CommandObject, manager: AccountManager
) -> None:
    args = (command.args or "").split()
    if not args:
        text, keyboard = await _home()
        await message.answer(text, reply_markup=keyboard)
        return

    sub = args[0].lower()
    if sub == "users":
        text, keyboard = await _users(0)
        await message.answer(text, reply_markup=keyboard)
        return

    if sub in {"block", "unblock"} and len(args) > 1 and args[1].lstrip("-").isdigit():
        user_id = int(args[1])
        if await db.get_user(user_id) is None:
            await message.answer("Пользователь не найден.")
            return
        await _apply_block(user_id, sub == "block", manager)
        text, keyboard = await _user_view(user_id)
        if text is not None:
            await message.answer(text, reply_markup=keyboard)
        return

    await message.answer(
        "Команды:\n"
        "/admin — панель\n"
        "/admin users — список пользователей\n"
        "/admin block &lt;id&gt; — заблокировать\n"
        "/admin unblock &lt;id&gt; — разблокировать"
    )


@router.callback_query(F.data == "admin:home")
async def cb_home(callback: CallbackQuery) -> None:
    text, keyboard = await _home()
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:users:"))
async def cb_users(callback: CallbackQuery) -> None:
    page = int((callback.data or "").split(":")[2])
    text, keyboard = await _users(max(0, page))
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:user:"))
async def cb_user(callback: CallbackQuery) -> None:
    user_id = int((callback.data or "").split(":")[2])
    text, keyboard = await _user_view(user_id)
    if text is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:block:"))
async def cb_block(callback: CallbackQuery, manager: AccountManager) -> None:
    user_id = int((callback.data or "").split(":")[2])
    await _apply_block(user_id, True, manager)
    text, keyboard = await _user_view(user_id)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Заблокирован")


@router.callback_query(F.data.startswith("admin:unblock:"))
async def cb_unblock(callback: CallbackQuery, manager: AccountManager) -> None:
    user_id = int((callback.data or "").split(":")[2])
    await _apply_block(user_id, False, manager)
    text, keyboard = await _user_view(user_id)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Разблокирован")

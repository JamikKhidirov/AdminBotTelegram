from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ...domain import Account
from ...storage import database as db
from ...telegram.manager import AccountManager
from ..access import is_admin
from ..keyboards import accounts_kb, account_kb, confirm_unlink_kb, main_kb
from ..render import edit
from ..views import account_name, account_text, accounts_text, esc, start_text

log = logging.getLogger(__name__)
router = Router(name="common")


async def _owned_account(user_id: int, account_id: int) -> Account | None:
    account = await db.get_account(account_id)
    if account is None or account.owner_user_id != user_id:
        return None
    return account


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, is_admin: bool = False) -> None:
    await state.clear()
    accounts = await db.list_accounts(message.from_user.id)
    await message.answer(
        start_text(accounts, is_admin),
        reply_markup=main_kb(is_admin, bool(accounts)),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, is_admin: bool = False) -> None:
    text = (
        "🤖 <b>Как это работает</b>\n\n"
        "Бот входит в <b>ваш</b> аккаунт через официальный MTProto API (Telethon), "
        "кэширует входящие сообщения и медиа, а когда сообщение удаляют — "
        "присылает вам его копию.\n\n"
        "<b>Команды</b>\n"
        "/start — меню\n"
        "/accounts — мои аккаунты\n"
        "/status — статус и статистика\n"
        "/settings — настройки\n"
        "/login — привязать ещё аккаунт\n"
        "/logout — отвязать аккаунт\n"
        "/cancel — отменить ввод\n\n"
        "⚠️ <b>Ограничения</b>\n"
        "• Секретные чаты Telegram недоступны через API.\n"
        "• Telegram не сообщает, кто именно удалил сообщение — показываю автора.\n"
        "• Файлы больше ~50 МБ не отправляются через Bot API.\n"
        "• Сообщения, отправленные пока бот был выключен, в кэш не попадут."
    )
    if is_admin:
        text += (
            "\n\n🛡 <b>Админ</b>: /admin — панель управления.\n"
            "Там доступны пользователи, аккаунты, health-check, поиск, "
            "очистка кэша, рассылка, обслуживание и журнал действий."
        )
    await message.answer(text)


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message,
    state: FSMContext,
    manager: AccountManager,
    is_admin: bool = False,
) -> None:
    await state.clear()
    await manager.cancel_login(message.from_user.id)
    accounts = await db.list_accounts(message.from_user.id)
    await message.answer("Отменено.", reply_markup=main_kb(is_admin, bool(accounts)))


@router.message(Command("accounts"))
@router.message(Command("status"))
async def cmd_accounts(message: Message) -> None:
    accounts = await db.list_accounts(message.from_user.id)
    await message.answer(accounts_text(accounts), reply_markup=accounts_kb(accounts))


@router.message(Command("whoami"))
async def cmd_whoami(message: Message) -> None:
    await message.answer(
        f"🆔 Ваш Telegram ID: <code>{message.from_user.id}</code>\n\n"
        "Если вы владелец бота — добавьте этот ID в <code>ADMIN_IDS</code> "
        "в файле .env и перезапустите бота, чтобы получить /admin."
    )


@router.message(Command("admin"))
async def cmd_admin_denied(message: Message) -> None:
    # Сюда попадают только не-админы: админский роутер обрабатывает /admin раньше.
    await message.answer("⛔ Команда доступна только администратору.")


@router.callback_query(F.data == "back")
async def cb_back(
    callback: CallbackQuery, state: FSMContext, is_admin: bool = False
) -> None:
    await state.clear()
    accounts = await db.list_accounts(callback.from_user.id)
    await edit(callback, start_text(accounts, is_admin), main_kb(is_admin, bool(accounts)))
    await callback.answer()


@router.callback_query(F.data == "accounts")
async def cb_accounts(callback: CallbackQuery) -> None:
    accounts = await db.list_accounts(callback.from_user.id)
    await edit(callback, accounts_text(accounts), accounts_kb(accounts))
    await callback.answer()


@router.callback_query(F.data.startswith("acc:view:"))
async def cb_account_view(callback: CallbackQuery) -> None:
    account_id = int((callback.data or "").split(":")[2])
    account = await _owned_account(callback.from_user.id, account_id)
    if account is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    stats = await db.stats(account.id)
    await edit(callback, account_text(account, stats), account_kb(account))
    await callback.answer()


@router.callback_query(F.data.startswith("acc:unlink:"))
async def cb_account_unlink(callback: CallbackQuery) -> None:
    account_id = int((callback.data or "").split(":")[2])
    account = await _owned_account(callback.from_user.id, account_id)
    if account is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    await edit(
        callback,
        f"Отвязать аккаунт <b>{esc(account_name(account))}</b>?\n\n"
        "Сессия будет удалена с сервера, а из Telegram аккаунт выйдет.",
        confirm_unlink_kb(account_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("acc:unlink_yes:"))
async def cb_account_unlink_yes(
    callback: CallbackQuery, manager: AccountManager
) -> None:
    account_id = int((callback.data or "").split(":")[2])
    ok = await manager.unlink_account(callback.from_user.id, account_id)
    if not ok:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    accounts = await db.list_accounts(callback.from_user.id)
    await edit(
        callback,
        "🚪 Аккаунт отвязан.\n\n" + accounts_text(accounts),
        accounts_kb(accounts),
    )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("admin:"))
async def cb_admin_denied(callback: CallbackQuery) -> None:
    await callback.answer("⛔ Только для администратора", show_alert=True)

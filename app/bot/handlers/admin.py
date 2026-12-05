from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

from ...config import settings
from ...storage import database as db
from ...telegram.manager import AccountManager
from ...utils import dir_size
from ..filters import IsAdmin
from ..keyboards import (
    admin_account_kb,
    admin_accounts_kb,
    admin_audit_kb,
    admin_broadcast_kb,
    admin_confirm_cache_kb,
    admin_confirm_unlink_kb,
    admin_kb,
    admin_user_kb,
    admin_users_kb,
)
from ..render import edit
from ..states import AdminBroadcast
from ..views import (
    admin_account_text,
    admin_accounts_text,
    admin_audit_text,
    admin_home_text,
    admin_search_text,
    admin_user_text,
    admin_users_text,
    esc,
)

log = logging.getLogger(__name__)
router = Router(name="admin")

# Только администраторы из ADMIN_IDS.
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

PAGE_SIZE = 10

_broadcast_running = False
_broadcast_tasks: set[asyncio.Task] = set()


# ------------------------------------------------------------------ helpers


def _parse_page(raw: str) -> int:
    raw = raw.strip()
    return max(0, int(raw)) if raw.isdigit() else 0


async def _home(
    manager: AccountManager, started_at: float = 0.0
) -> tuple[str, InlineKeyboardMarkup]:
    maintenance = await db.get_bot_bool("maintenance", False)
    media_size = await asyncio.to_thread(dir_size, settings.media_dir)
    try:
        db_size = settings.db_path.stat().st_size
    except OSError:
        db_size = 0
    text = admin_home_text(
        users=await db.count_users(),
        blocked=await db.count_blocked_users(),
        accounts=await db.count_accounts(),
        active=await db.count_active_accounts(),
        clients=manager.active_clients_count(),
        stats=await db.stats(),
        db_size=db_size,
        media_size=media_size,
        maintenance=maintenance,
        uptime=time.time() - started_at if started_at else 0.0,
    )
    return text, admin_kb(maintenance)


async def _users(page: int) -> tuple[str, InlineKeyboardMarkup]:
    users = await db.list_users(PAGE_SIZE, page * PAGE_SIZE)
    total = await db.count_users()
    has_next = (page + 1) * PAGE_SIZE < total
    return admin_users_text(users, page, total), admin_users_kb(users, page, has_next)


async def _user_view(
    user_id: int, manager: AccountManager
) -> tuple[str | None, InlineKeyboardMarkup | None]:
    user = await db.get_user(user_id)
    if user is None:
        return None, None

    accounts = await db.list_accounts(user_id)
    totals = {"messages": 0, "chats": 0, "deleted": 0}
    healths: dict[int, str] = {}
    for account in accounts:
        stats = await db.stats(account.id)
        for key in totals:
            totals[key] += stats.get(key, 0)
        healths[account.id] = manager.health(account)

    return admin_user_text(user, accounts, totals, healths), admin_user_kb(user, accounts)


async def _accounts(
    page: int, manager: AccountManager
) -> tuple[str, InlineKeyboardMarkup]:
    accounts = await db.list_accounts_page(PAGE_SIZE, page * PAGE_SIZE)
    total = await db.count_accounts()
    has_next = (page + 1) * PAGE_SIZE < total
    healths = {account.id: manager.health(account) for account in accounts}
    return (
        admin_accounts_text(accounts, healths, page, total),
        admin_accounts_kb(accounts, page, has_next),
    )


async def _account_view(
    account_id: int, manager: AccountManager
) -> tuple[str | None, InlineKeyboardMarkup | None]:
    account = await db.get_account_with_owner(account_id)
    if account is None:
        return None, None
    stats = await db.stats(account.id)
    return (
        admin_account_text(account, stats, manager.health(account)),
        admin_account_kb(account),
    )


async def _audit(page: int) -> tuple[str, InlineKeyboardMarkup]:
    entries = await db.list_admin_audit(PAGE_SIZE, page * PAGE_SIZE)
    total = await db.count_admin_audit()
    has_next = (page + 1) * PAGE_SIZE < total
    return admin_audit_text(entries, page, total), admin_audit_kb(page, has_next)


async def _apply_block(
    admin_id: int,
    user_id: int,
    blocked: bool,
    manager: AccountManager,
) -> None:
    await db.set_user_blocked(user_id, blocked)
    await db.log_admin_action(
        admin_id, "block" if blocked else "unblock", target=str(user_id)
    )
    if blocked:
        await manager.stop_owner_accounts(user_id)
        log.info("Пользователь %s заблокирован администратором %s", user_id, admin_id)
        return

    log.info("Пользователь %s разблокирован администратором %s", user_id, admin_id)
    for account in await db.list_accounts(user_id):
        if account.is_active:
            try:
                await manager.start_account(account)
            except Exception:
                log.exception(
                    "Не удалось запустить аккаунт %s после разблокировки", account.id
                )


async def _set_account_active(
    admin_id: int,
    account_id: int,
    active: bool,
    manager: AccountManager,
) -> bool:
    account = await db.get_account_with_owner(account_id)
    if account is None:
        return False

    await db.set_account_active(account_id, active)
    if active:
        try:
            await manager.start_account(account)
        except Exception:
            log.exception("Не удалось запустить аккаунт %s", account_id)
    else:
        await manager.stop_account(account_id)

    await db.log_admin_action(
        admin_id,
        "account_start" if active else "account_stop",
        target=str(account_id),
    )
    return True


async def _clear_cache(kind: str, target_id: int) -> tuple[int, int]:
    if kind == "user":
        files = await db.clear_accounts_cache(target_id)
    else:
        files = await db.clear_cache(target_id)

    removed = 0
    for file_path in files:
        try:
            Path(file_path).unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return len(files), removed


async def _send_broadcast(bot: Bot, user_id: int, text: str) -> None:
    try:
        await bot.send_message(
            user_id,
            text,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except TelegramBadRequest:
        await bot.send_message(
            user_id,
            text,
            parse_mode=None,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )


async def _broadcast_worker(bot: Bot, admin_id: int, text: str) -> None:
    global _broadcast_running

    sent = failed = skipped = 0
    try:
        users = await db.list_users(100000, 0)
        for user in users:
            if user.is_blocked:
                skipped += 1
                continue
            try:
                await _send_broadcast(bot, user.user_id, text)
                sent += 1
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
                try:
                    await _send_broadcast(bot, user.user_id, text)
                    sent += 1
                except Exception:
                    failed += 1
            except TelegramForbiddenError:
                failed += 1
            except Exception:
                log.exception("Ошибка рассылки пользователю %s", user.user_id)
                failed += 1
            await asyncio.sleep(0.05)

        await db.log_admin_action(
            admin_id,
            "broadcast",
            details=f"отправлено: {sent}, ошибок: {failed}, пропущено: {skipped}",
        )
        try:
            await bot.send_message(
                admin_id,
                "📢 <b>Рассылка завершена</b>\n\n"
                f"✅ Отправлено: <b>{sent}</b>\n"
                f"❌ Ошибок: <b>{failed}</b>\n"
                f"⏭ Пропущено (заблокированы): <b>{skipped}</b>",
            )
        except Exception:
            log.exception("Не удалось отправить отчёт о рассылке")
    finally:
        _broadcast_running = False


# ----------------------------------------------------------------- commands


@router.message(Command("admin"))
async def cmd_admin(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    manager: AccountManager,
    started_at: float = 0.0,
) -> None:
    raw = (command.args or "").strip()
    head, _, rest = raw.partition(" ")
    sub = head.lower()
    rest = rest.strip()
    await state.clear()

    if not sub:
        text, keyboard = await _home(manager, started_at)
        await message.answer(text, reply_markup=keyboard)
        return

    if sub == "users":
        text, keyboard = await _users(_parse_page(rest))
        await message.answer(text, reply_markup=keyboard)
        return

    if sub == "user" and rest.isdigit():
        text, keyboard = await _user_view(int(rest), manager)
        if text is None:
            await message.answer("Пользователь не найден.")
            return
        await message.answer(text, reply_markup=keyboard)
        return

    if sub == "accounts":
        text, keyboard = await _accounts(_parse_page(rest), manager)
        await message.answer(text, reply_markup=keyboard)
        return

    if sub == "account" and rest.isdigit():
        text, keyboard = await _account_view(int(rest), manager)
        if text is None:
            await message.answer("Аккаунт не найден.")
            return
        await message.answer(text, reply_markup=keyboard)
        return

    if sub == "search":
        if not rest:
            await message.answer(
                "Использование: <code>/admin search &lt;ID | @username | имя&gt;</code>"
            )
            return
        users = await db.search_users(rest, PAGE_SIZE, 0)
        total = await db.count_search_users(rest)
        await message.answer(
            admin_search_text(users, rest, total),
            reply_markup=admin_users_kb(users, 0, False),
        )
        return

    if sub == "audit":
        text, keyboard = await _audit(_parse_page(rest))
        await message.answer(text, reply_markup=keyboard)
        return

    if sub in {"block", "unblock"} and rest.isdigit():
        user_id = int(rest)
        if await db.get_user(user_id) is None:
            await message.answer("Пользователь не найден.")
            return
        await _apply_block(message.from_user.id, user_id, sub == "block", manager)
        text, keyboard = await _user_view(user_id, manager)
        if text is not None:
            await message.answer(text, reply_markup=keyboard)
        return

    if sub in {"start", "stop"} and rest.isdigit():
        account_id = int(rest)
        if not await _set_account_active(
            message.from_user.id, account_id, sub == "start", manager
        ):
            await message.answer("Аккаунт не найден.")
            return
        text, keyboard = await _account_view(account_id, manager)
        if text is not None:
            await message.answer(text, reply_markup=keyboard)
        return

    if sub == "clearcache":
        parts = rest.split()
        if len(parts) != 2 or parts[0] not in {"user", "account"} or not parts[1].isdigit():
            await message.answer(
                "Использование: <code>/admin clearcache user|account &lt;id&gt;</code>"
            )
            return
        kind, target_id = parts[0], int(parts[1])
        if kind == "user":
            user = await db.get_user(target_id)
            if user is None:
                await message.answer("Пользователь не найден.")
                return
            label = esc(user.first_name or user.username or str(user.user_id))
        else:
            account = await db.get_account_with_owner(target_id)
            if account is None:
                await message.answer("Аккаунт не найден.")
                return
            label = esc(account.tg_name or account.tg_username or str(account.tg_user_id))
        await message.answer(
            f"🧹 Очистить кэш <b>{kind}</b> <b>{label}</b>?\n\n"
            "Записи и скачанные медиафайлы будут удалены.",
            reply_markup=admin_confirm_cache_kb(kind, target_id),
        )
        return

    if sub == "unlink" and rest.isdigit():
        account_id = int(rest)
        account = await db.get_account_with_owner(account_id)
        if account is None:
            await message.answer("Аккаунт не найден.")
            return
        name = esc(account.tg_name or account.tg_username or str(account.tg_user_id))
        await message.answer(
            f"🚪 Отвязать аккаунт <b>{name}</b> у пользователя "
            f"<code>{account.owner_user_id}</code>?\n\n"
            "Сессия будет завершена, данные аккаунта и медиа удалены. "
            "Владелец получит уведомление и сможет привязать аккаунт заново.",
            reply_markup=admin_confirm_unlink_kb(account_id),
        )
        return

    if sub == "broadcast":
        if not rest:
            await message.answer(
                "Использование: <code>/admin broadcast &lt;текст&gt;</code>\n"
                "Текст уйдёт всем незаблокированным пользователям."
            )
            return
        if len(rest) > 3500:
            await message.answer("Слишком длинный текст: максимум 3500 символов.")
            return
        recipients = await db.count_not_blocked_users()
        if recipients <= 0:
            await message.answer("Нет пользователей для рассылки.")
            return
        await state.set_state(AdminBroadcast.confirm)
        await state.update_data(broadcast_text=rest)
        await message.answer(
            f"📢 <b>Подтвердите рассылку</b>\n\n"
            f"Получателей: <b>{recipients}</b>\n\n"
            f"<blockquote>{esc(rest[:500])}</blockquote>",
            reply_markup=admin_broadcast_kb(),
        )
        return

    if sub == "maintenance":
        value = rest.lower()
        if value not in {"on", "off", "1", "0", "вкл", "выкл"}:
            current = await db.get_bot_bool("maintenance", False)
            await message.answer(
                f"Обслуживание: {'включено' if current else 'выключено'}\n"
                "Использование: <code>/admin maintenance on|off</code>"
            )
            return
        enabled = value in {"on", "1", "вкл"}
        await db.set_bot_bool("maintenance", enabled)
        await db.log_admin_action(
            message.from_user.id,
            "maintenance_on" if enabled else "maintenance_off",
        )
        await message.answer(
            f"🛠 Режим обслуживания {'включён' if enabled else 'выключен'}.\n"
            + (
                "Пользователи видят заглушку, админы работают как обычно."
                if enabled
                else "Бот снова доступен всем."
            )
        )
        return

    await message.answer(
        "🛡 <b>Админ-команды</b>\n\n"
        "/admin — панель\n"
        "/admin users [стр.] — пользователи\n"
        "/admin user &lt;id&gt; — карточка пользователя\n"
        "/admin accounts [стр.] — все аккаунты\n"
        "/admin account &lt;id&gt; — карточка аккаунта\n"
        "/admin search &lt;id|@username|имя&gt; — поиск\n"
        "/admin audit [стр.] — журнал действий\n"
        "/admin block|unblock &lt;user_id&gt;\n"
        "/admin start|stop &lt;account_id&gt;\n"
        "/admin clearcache user|account &lt;id&gt;\n"
        "/admin unlink &lt;account_id&gt;\n"
        "/admin broadcast &lt;текст&gt;\n"
        "/admin maintenance on|off\n\n"
        "🔒 Сессии, номера телефонов, чаты и тексты сообщений не показываются."
    )


# ---------------------------------------------------------------- callbacks


@router.callback_query(F.data == "admin:home")
async def cb_home(
    callback: CallbackQuery,
    state: FSMContext,
    manager: AccountManager,
    started_at: float = 0.0,
) -> None:
    await state.clear()
    text, keyboard = await _home(manager, started_at)
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:users:"))
async def cb_users(callback: CallbackQuery) -> None:
    page = int((callback.data or "").split(":")[2])
    text, keyboard = await _users(max(0, page))
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:user:"))
async def cb_user(callback: CallbackQuery, manager: AccountManager) -> None:
    user_id = int((callback.data or "").split(":")[2])
    text, keyboard = await _user_view(user_id, manager)
    if text is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:accounts:"))
async def cb_accounts(callback: CallbackQuery, manager: AccountManager) -> None:
    page = int((callback.data or "").split(":")[2])
    text, keyboard = await _accounts(max(0, page), manager)
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:account:"))
async def cb_account(callback: CallbackQuery, manager: AccountManager) -> None:
    account_id = int((callback.data or "").split(":")[2])
    text, keyboard = await _account_view(account_id, manager)
    if text is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:audit:"))
async def cb_audit(callback: CallbackQuery) -> None:
    page = int((callback.data or "").split(":")[2])
    text, keyboard = await _audit(max(0, page))
    await edit(callback, text, keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("admin:block:"))
async def cb_block(callback: CallbackQuery, manager: AccountManager) -> None:
    user_id = int((callback.data or "").split(":")[2])
    await _apply_block(callback.from_user.id, user_id, True, manager)
    text, keyboard = await _user_view(user_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Заблокирован")


@router.callback_query(F.data.startswith("admin:unblock:"))
async def cb_unblock(callback: CallbackQuery, manager: AccountManager) -> None:
    user_id = int((callback.data or "").split(":")[2])
    await _apply_block(callback.from_user.id, user_id, False, manager)
    text, keyboard = await _user_view(user_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Разблокирован")


@router.callback_query(F.data.startswith("admin:start:"))
async def cb_start(callback: CallbackQuery, manager: AccountManager) -> None:
    account_id = int((callback.data or "").split(":")[2])
    if not await _set_account_active(
        callback.from_user.id, account_id, True, manager
    ):
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    text, keyboard = await _account_view(account_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Запущен")


@router.callback_query(F.data.startswith("admin:stop:"))
async def cb_stop(callback: CallbackQuery, manager: AccountManager) -> None:
    account_id = int((callback.data or "").split(":")[2])
    if not await _set_account_active(
        callback.from_user.id, account_id, False, manager
    ):
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    text, keyboard = await _account_view(account_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Остановлен")


@router.callback_query(F.data.startswith("admin:clear:user:"))
async def cb_clear_user(callback: CallbackQuery) -> None:
    user_id = int((callback.data or "").split(":")[3])
    user = await db.get_user(user_id)
    if user is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    label = esc(user.first_name or user.username or str(user.user_id))
    await edit(
        callback,
        f"🧹 Очистить кэш пользователя <b>{label}</b>?\n\n"
        "Записи и медиа всех его аккаунтов будут удалены.",
        admin_confirm_cache_kb("user", user_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:clear:account:"))
async def cb_clear_account(callback: CallbackQuery) -> None:
    account_id = int((callback.data or "").split(":")[3])
    account = await db.get_account_with_owner(account_id)
    if account is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    label = esc(account.tg_name or account.tg_username or str(account.tg_user_id))
    await edit(
        callback,
        f"🧹 Очистить кэш аккаунта <b>{label}</b>?\n\n"
        "Записи и скачанные медиа будут удалены.",
        admin_confirm_cache_kb("account", account_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:clear_yes:"))
async def cb_clear_yes(callback: CallbackQuery, manager: AccountManager) -> None:
    parts = (callback.data or "").split(":")
    kind, target_id = parts[2], int(parts[3])
    total, removed = await _clear_cache(kind, target_id)
    await db.log_admin_action(
        callback.from_user.id,
        "cache_clear_user" if kind == "user" else "cache_clear_account",
        target=str(target_id),
        details=f"файлов удалено: {removed} из {total}",
    )

    if kind == "user":
        text, keyboard = await _user_view(target_id, manager)
    else:
        text, keyboard = await _account_view(target_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer(f"Кэш очищен: файлов {removed}", show_alert=True)


@router.callback_query(F.data.startswith("admin:unlink:"))
async def cb_unlink(callback: CallbackQuery) -> None:
    account_id = int((callback.data or "").split(":")[2])
    account = await db.get_account_with_owner(account_id)
    if account is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return
    name = esc(account.tg_name or account.tg_username or str(account.tg_user_id))
    await edit(
        callback,
        f"🚪 Отвязать аккаунт <b>{name}</b>?\n\n"
        f"Владелец: <code>{account.owner_user_id}</code>\n"
        "Сессия будет завершена, данные и медиа удалены.",
        admin_confirm_unlink_kb(account_id),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:unlink_yes:"))
async def cb_unlink_yes(callback: CallbackQuery, manager: AccountManager) -> None:
    account_id = int((callback.data or "").split(":")[2])
    account = await db.get_account_with_owner(account_id)
    if account is None:
        await callback.answer("Аккаунт не найден", show_alert=True)
        return

    owner_id = account.owner_user_id
    name = account.tg_name or account.tg_username or f"ID {account.tg_user_id}"
    ok = await manager.unlink_account(owner_id, account_id)
    if not ok:
        await callback.answer("Не удалось отвязать аккаунт", show_alert=True)
        return

    await db.log_admin_action(
        callback.from_user.id, "account_unlink", target=str(account_id)
    )
    await manager.notifier.notify_text(
        owner_id,
        f"🚪 Аккаунт <b>{esc(name)}</b> отвязан администратором.\n\n"
        "Сессия завершена, данные удалены. Привязать аккаунт заново: /accounts",
    )

    text, keyboard = await _user_view(owner_id, manager)
    if text is not None:
        await edit(callback, text, keyboard)
    await callback.answer("Аккаунт отвязан")


@router.callback_query(F.data == "admin:maint")
async def cb_maintenance(
    callback: CallbackQuery,
    manager: AccountManager,
    started_at: float = 0.0,
) -> None:
    enabled = not await db.get_bot_bool("maintenance", False)
    await db.set_bot_bool("maintenance", enabled)
    await db.log_admin_action(
        callback.from_user.id,
        "maintenance_on" if enabled else "maintenance_off",
    )
    text, keyboard = await _home(manager, started_at)
    await edit(callback, text, keyboard)
    await callback.answer(
        "Обслуживание включено" if enabled else "Обслуживание выключено"
    )


@router.callback_query(F.data == "admin:search_help")
async def cb_search_help(callback: CallbackQuery) -> None:
    await callback.answer(
        "Отправьте: /admin search <ID | @username | имя>", show_alert=True
    )


@router.callback_query(F.data == "admin:broadcast_help")
async def cb_broadcast_help(callback: CallbackQuery) -> None:
    await callback.answer(
        "Отправьте: /admin broadcast <текст>", show_alert=True
    )


@router.callback_query(F.data == "admin:broadcast_yes")
async def cb_broadcast_yes(
    callback: CallbackQuery,
    state: FSMContext,
    manager: AccountManager,
    started_at: float = 0.0,
) -> None:
    global _broadcast_running

    if _broadcast_running:
        await callback.answer("Рассылка уже идёт", show_alert=True)
        return

    data = await state.get_data()
    text = (data.get("broadcast_text") or "").strip()
    await state.clear()
    if not text:
        await callback.answer("Текст рассылки потерян, отправьте команду заново", show_alert=True)
        return

    _broadcast_running = True
    task = asyncio.create_task(
        _broadcast_worker(callback.bot, callback.from_user.id, text)
    )
    _broadcast_tasks.add(task)
    task.add_done_callback(_broadcast_tasks.discard)

    await edit(
        callback,
        "📢 <b>Рассылка запущена.</b>\n\n"
        "Сообщения уходят с ограничением скорости. "
        "Итоговый отчёт придёт отдельным сообщением.",
        admin_kb(await db.get_bot_bool("maintenance", False)),
    )
    await callback.answer("Запущено")


@router.callback_query(F.data == "admin:broadcast_no")
async def cb_broadcast_no(
    callback: CallbackQuery,
    state: FSMContext,
    manager: AccountManager,
    started_at: float = 0.0,
) -> None:
    await state.clear()
    text, keyboard = await _home(manager, started_at)
    await edit(callback, text, keyboard)
    await callback.answer("Отменено")

from __future__ import annotations

import html
from datetime import datetime

from ..domain import Account, UserRecord


def esc(value: str | None) -> str:
    return html.escape(value or "", quote=False)


def fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    try:
        return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")
    except (OSError, OverflowError, ValueError):
        return "—"


def account_name(account: Account) -> str:
    return account.tg_name or account.tg_username or f"ID {account.tg_user_id}"


def account_status(account: Account) -> str:
    return "✅ активен" if account.is_active else "⏸ остановлен"


def start_text(accounts: list[Account], is_admin: bool) -> str:
    if accounts:
        lines = [
            "👋 <b>Привет!</b>",
            "",
            f"К боту привязано аккаунтов: <b>{len(accounts)}</b>.",
            "Бот присылает сюда сообщения, которые удаляют в ваших чатах, "
            "а также «исчезающие» сообщения.",
            "",
            "Команды: /accounts · /status · /settings · /help",
        ]
        if is_admin:
            lines.append("\n🛡 Доступна админка: /admin")
        return "\n".join(lines)

    return (
        "👋 <b>Привет!</b>\n\n"
        "Этот бот следит за вашими чатами и присылает сюда удалённые сообщения: "
        "текст, фото, видео, голосовые, стикеры и другое.\n\n"
        "Чтобы начать, привяжите <b>свой</b> Telegram-аккаунт по кнопке ниже. "
        "Понадобится номер телефона, код из Telegram и пароль 2FA (если включён).\n\n"
        "🔒 Сессия хранится в зашифрованном виде только на этом сервере."
    )


def accounts_text(accounts: list[Account]) -> str:
    if not accounts:
        return (
            "👤 <b>Мои аккаунты</b>\n\n"
            "Пока ничего не привязано. Нажмите «Привязать аккаунт»."
        )

    lines = ["👤 <b>Мои аккаунты</b>", ""]
    for index, account in enumerate(accounts, 1):
        username = f" @{esc(account.tg_username)}" if account.tg_username else ""
        lines.append(
            f"{index}. <b>{esc(account_name(account))}</b>{username}\n"
            f"   ID: <code>{account.tg_user_id}</code> · {account_status(account)}"
        )
    return "\n".join(lines)


def account_text(account: Account, stats: dict[str, int]) -> str:
    username = f"@{esc(account.tg_username)}" if account.tg_username else "—"
    return (
        "👤 <b>Аккаунт</b>\n\n"
        f"Имя: <b>{esc(account_name(account))}</b>\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{account.tg_user_id}</code>\n"
        f"Статус: {account_status(account)}\n"
        f"Привязан: {fmt_ts(account.created_ts)}\n\n"
        f"💾 Сообщений в кэше: <b>{stats.get('messages', 0)}</b>\n"
        f"💬 Чатов: <b>{stats.get('chats', 0)}</b>\n"
        f"🗑 Удалений: <b>{stats.get('deleted', 0)}</b>"
    )


def settings_text(download: bool, notify_ttl: bool, notify_own: bool) -> str:
    return (
        "⚙️ <b>Настройки</b>\n\n"
        "Настройки применяются ко всем вашим привязанным аккаунтам.\n\n"
        "• <b>Скачивать медиа</b> — сохранять фото/видео сразу при получении, "
        "чтобы показать после удаления.\n"
        "• <b>Исчезающие сообщения</b> — уведомлять о сообщениях с таймером "
        "сразу, пока контент ещё доступен.\n"
        "• <b>Свои удаления</b> — показывать и ваши собственные удалённые сообщения."
    )


def admin_home_text(
    users: int,
    blocked: int,
    accounts: int,
    active: int,
    stats: dict[str, int],
) -> str:
    return (
        "🛡 <b>Админка</b>\n\n"
        f"👥 Пользователей: <b>{users}</b> (заблокировано: {blocked})\n"
        f"🔗 Аккаунтов: <b>{accounts}</b> (активных: {active})\n\n"
        f"💾 Сообщений в кэше: <b>{stats.get('messages', 0)}</b>\n"
        f"💬 Чатов: <b>{stats.get('chats', 0)}</b>\n"
        f"🗑 Удалений: <b>{stats.get('deleted', 0)}</b>\n\n"
        "Доступны только агрегированные данные — содержимое чужих сообщений "
        "админка не показывает."
    )


def admin_users_text(users: list[UserRecord], page: int, total: int) -> str:
    lines = [f"👥 <b>Пользователи</b> (стр. {page + 1}, всего {total})", ""]
    if not users:
        lines.append("Пусто.")
    for user in users:
        name = esc(user.first_name or user.username or str(user.user_id))
        username = f" @{esc(user.username)}" if user.username else ""
        status = "⛔ заблокирован" if user.is_blocked else "✅ активен"
        lines.append(
            f"• <b>{name}</b>{username}\n"
            f"  ID: <code>{user.user_id}</code> · {status}"
        )
    return "\n".join(lines)


def admin_user_text(user: UserRecord, accounts: list[Account]) -> str:
    name = esc(user.first_name or user.username or str(user.user_id))
    username = f"@{esc(user.username)}" if user.username else "—"
    status = "⛔ заблокирован" if user.is_blocked else "✅ активен"
    lines = [
        "👤 <b>Пользователь</b>",
        "",
        f"Имя: <b>{name}</b>",
        f"Username: {username}",
        f"ID: <code>{user.user_id}</code>",
        f"Статус: {status}",
        f"Первый вход: {fmt_ts(user.created_ts)}",
        f"Последняя активность: {fmt_ts(user.last_seen_ts)}",
        "",
        f"🔗 Аккаунтов: <b>{len(accounts)}</b>",
    ]
    for account in accounts:
        lines.append(
            f"• {esc(account_name(account))} — <code>{account.tg_user_id}</code> · "
            f"{account_status(account)}"
        )
    return "\n".join(lines)

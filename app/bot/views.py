from __future__ import annotations

import html
from datetime import datetime

from ..domain import Account, AccountWithOwner, AuditEntry, UserRecord
from ..utils import human_size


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


HEALTH_LABELS = {
    "работает": "🟢 работает",
    "остановлен": "⏸ остановлен",
    "не подключён": "🟡 не подключён",
    "сессия отозвана": "🔴 сессия отозвана",
    "нет соединения": "🟠 нет соединения",
}

AUDIT_LABELS = {
    "block": "блокировка пользователя",
    "unblock": "разблокировка пользователя",
    "account_start": "запуск аккаунта",
    "account_stop": "остановка аккаунта",
    "account_unlink": "отвязка аккаунта",
    "cache_clear_user": "очистка кэша пользователя",
    "cache_clear_account": "очистка кэша аккаунта",
    "maintenance_on": "включение обслуживания",
    "maintenance_off": "выключение обслуживания",
    "broadcast": "рассылка",
}


def health_label(health: str) -> str:
    return HEALTH_LABELS.get(health, health)


def fmt_duration(seconds: float) -> str:
    total = int(max(0, seconds))
    if total <= 0:
        return "—"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}д")
    if hours:
        parts.append(f"{hours}ч")
    if minutes or not parts:
        parts.append(f"{minutes}м")
    return " ".join(parts)


def admin_home_text(
    users: int,
    blocked: int,
    accounts: int,
    active: int,
    clients: int,
    stats: dict[str, int],
    db_size: int,
    media_size: int,
    maintenance: bool,
    uptime: float,
) -> str:
    maintenance_text = "🛠 <b>включён</b>" if maintenance else "✅ выключен"
    return (
        "🛡 <b>Админка</b>\n\n"
        f"⏱ Uptime: <b>{fmt_duration(uptime)}</b>\n"
        f"👥 Пользователей: <b>{users}</b> (заблокировано: {blocked})\n"
        f"🔗 Аккаунтов: <b>{accounts}</b> (активных: {active}, клиентов: {clients})\n\n"
        f"💾 Сообщений в кэше: <b>{stats.get('messages', 0)}</b>\n"
        f"💬 Чатов: <b>{stats.get('chats', 0)}</b>\n"
        f"🗑 Удалений: <b>{stats.get('deleted', 0)}</b>\n"
        f"🗄 БД: <b>{human_size(db_size)}</b> · медиа: <b>{human_size(media_size)}</b>\n\n"
        f"Обслуживание: {maintenance_text}\n\n"
        "🔒 Админка показывает только метаданные и счётчики. Сессии, номера "
        "телефонов, списки чатов и тексты сообщений недоступны."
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


def admin_user_text(
    user: UserRecord,
    accounts: list[Account],
    totals: dict[str, int],
    healths: dict[int, str],
) -> str:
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
        f"💾 Сообщений в кэше: <b>{totals.get('messages', 0)}</b>",
        f"💬 Чатов: <b>{totals.get('chats', 0)}</b>",
        f"🗑 Удалений: <b>{totals.get('deleted', 0)}</b>",
    ]
    if accounts:
        lines.append("")
        for account in accounts:
            health = health_label(healths.get(account.id, "не подключён"))
            lines.append(
                f"• {esc(account_name(account))} — <code>{account.tg_user_id}</code>\n"
                f"  {health}"
            )
    lines.append("")
    lines.append(
        "🔒 Номера телефонов не хранятся. Сессии, списки чатов и переписка "
        "в админке не показываются."
    )
    return "\n".join(lines)


def admin_search_text(
    users: list[UserRecord], term: str, total: int
) -> str:
    lines = [f"🔎 <b>Поиск:</b> <code>{esc(term)}</code> · найдено: <b>{total}</b>", ""]
    if not users:
        lines.append("Ничего не найдено.")
    for user in users:
        name = esc(user.first_name or user.username or str(user.user_id))
        username = f" @{esc(user.username)}" if user.username else ""
        status = "⛔" if user.is_blocked else "✅"
        lines.append(f"{status} <b>{name}</b>{username} · <code>{user.user_id}</code>")
    return "\n".join(lines)


def admin_accounts_text(
    accounts: list[AccountWithOwner],
    healths: dict[int, str],
    page: int,
    total: int,
) -> str:
    lines = [f"🔗 <b>Аккаунты</b> (стр. {page + 1}, всего {total})", ""]
    if not accounts:
        lines.append("Пусто.")
    for account in accounts:
        name = esc(account.tg_name or account.tg_username or f"ID {account.tg_user_id}")
        owner = esc(
            account.owner_first_name
            or account.owner_username
            or str(account.owner_user_id)
        )
        health = health_label(healths.get(account.id, "не подключён"))
        lines.append(
            f"• <b>{name}</b> · <code>{account.tg_user_id}</code>\n"
            f"  владелец: {owner} · <code>{account.owner_user_id}</code>\n"
            f"  {health}"
        )
    return "\n".join(lines)


def admin_account_text(
    account: AccountWithOwner,
    stats: dict[str, int],
    health: str,
) -> str:
    name = esc(account.tg_name or account.tg_username or f"ID {account.tg_user_id}")
    username = f"@{esc(account.tg_username)}" if account.tg_username else "—"
    owner_name = esc(
        account.owner_first_name or account.owner_username or str(account.owner_user_id)
    )
    owner_username = (
        f"@{esc(account.owner_username)}" if account.owner_username else "—"
    )
    return (
        "🔗 <b>Аккаунт</b>\n\n"
        f"Имя: <b>{name}</b>\n"
        f"Username: {username}\n"
        f"Telegram ID: <code>{account.tg_user_id}</code>\n"
        f"Состояние: {health_label(health)}\n"
        f"Привязан: {fmt_ts(account.created_ts)}\n\n"
        f"👤 Владелец: <b>{owner_name}</b>\n"
        f"Username: {owner_username}\n"
        f"ID: <code>{account.owner_user_id}</code>\n\n"
        f"💾 Сообщений в кэше: <b>{stats.get('messages', 0)}</b>\n"
        f"💬 Чатов: <b>{stats.get('chats', 0)}</b>\n"
        f"🗑 Удалений: <b>{stats.get('deleted', 0)}</b>\n\n"
        "🔒 Номер телефона не хранится. Сессия зашифрована и не показывается. "
        "Содержимое чатов недоступно."
    )


def admin_audit_text(
    entries: list[AuditEntry], page: int, total: int
) -> str:
    lines = [f"📝 <b>Журнал действий</b> (стр. {page + 1}, всего {total})", ""]
    if not entries:
        lines.append("Пока пусто.")
    for entry in entries:
        action = AUDIT_LABELS.get(entry.action, entry.action)
        target = f" · цель: <code>{esc(entry.target)}</code>" if entry.target else ""
        details = f"\n  {esc(entry.details)}" if entry.details else ""
        lines.append(
            f"• <b>{esc(action)}</b>{target}\n"
            f"  админ: <code>{entry.admin_id}</code> · {fmt_ts(entry.created_ts)}{details}"
        )
    return "\n".join(lines)

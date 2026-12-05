from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..domain import Account, UserRecord


def _account_label(account: Account) -> str:
    name = account.tg_name or account.tg_username or f"ID {account.tg_user_id}"
    mark = "✅" if account.is_active else "⏸"
    return f"{mark} {name}"


def main_kb(is_admin: bool, has_accounts: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if has_accounts:
        rows.append([InlineKeyboardButton(text="👤 Мои аккаунты", callback_data="accounts")])
        rows.append([InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="login")])
    else:
        rows.append([InlineKeyboardButton(text="🔐 Привязать аккаунт", callback_data="login")])
    rows.append([InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings")])
    if is_admin:
        rows.append([InlineKeyboardButton(text="🛡 Админка", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def accounts_kb(accounts: list[Account]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=_account_label(a), callback_data=f"acc:view:{a.id}")]
        for a in accounts
    ]
    rows.append([InlineKeyboardButton(text="➕ Добавить аккаунт", callback_data="login")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def account_kb(account: Account) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚪 Отвязать аккаунт", callback_data=f"acc:unlink:{account.id}"
                )
            ],
            [InlineKeyboardButton(text="⬅️ К аккаунтам", callback_data="accounts")],
        ]
    )


def confirm_unlink_kb(account_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, отвязать", callback_data=f"acc:unlink_yes:{account_id}"
                )
            ],
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"acc:view:{account_id}")],
        ]
    )


def settings_kb(download: bool, notify_ttl: bool, notify_own: bool) -> InlineKeyboardMarkup:
    def mark(value: bool) -> str:
        return "✅" if value else "❌"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Скачивать медиа: {mark(download)}",
                    callback_data="toggle:download_media",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Исчезающие сообщения: {mark(notify_ttl)}",
                    callback_data="toggle:notify_ttl",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"Свои удаления: {mark(notify_own)}",
                    callback_data="toggle:notify_own",
                )
            ],
            [InlineKeyboardButton(text="🧹 Очистить кэш", callback_data="cache_clear")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")],
        ]
    )


def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users:0")],
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="admin:home")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back")],
        ]
    )


def admin_users_kb(
    users: list[UserRecord], page: int, has_next: bool
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for user in users:
        name = user.first_name or user.username or str(user.user_id)
        mark = "⛔" if user.is_blocked else "✅"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{mark} {name} · {user.user_id}",
                    callback_data=f"admin:user:{user.user_id}",
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"admin:users:{page - 1}"))
    if has_next:
        nav.append(InlineKeyboardButton(text="➡️", callback_data=f"admin:users:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="⬅️ В админку", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_user_kb(user: UserRecord) -> InlineKeyboardMarkup:
    if user.is_blocked:
        action = InlineKeyboardButton(
            text="✅ Разблокировать", callback_data=f"admin:unblock:{user.user_id}"
        )
    else:
        action = InlineKeyboardButton(
            text="⛔ Заблокировать", callback_data=f"admin:block:{user.user_id}"
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [action],
            [InlineKeyboardButton(text="⬅️ К пользователям", callback_data="admin:users:0")],
        ]
    )

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from ..domain import Account, AccountWithOwner, UserRecord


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


def _admin_label(value: str, limit: int = 48) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def admin_kb(maintenance: bool) -> InlineKeyboardMarkup:
    maintenance_text = "🛠 Обслуживание: вкл" if maintenance else "🛠 Обслуживание: выкл"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users:0")],
            [InlineKeyboardButton(text="🔗 Аккаунты", callback_data="admin:accounts:0")],
            [InlineKeyboardButton(text="📝 Журнал действий", callback_data="admin:audit:0")],
            [InlineKeyboardButton(text="🔎 Поиск", callback_data="admin:search_help")],
            [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin:broadcast_help")],
            [InlineKeyboardButton(text=maintenance_text, callback_data="admin:maint")],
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
                    text=_admin_label(f"{mark} {name} · {user.user_id}"),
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
    rows.append([InlineKeyboardButton(text="🔎 Поиск", callback_data="admin:search_help")])
    rows.append([InlineKeyboardButton(text="⬅️ В админку", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_user_kb(user: UserRecord, accounts: list[Account]) -> InlineKeyboardMarkup:
    if user.is_blocked:
        action = InlineKeyboardButton(
            text="✅ Разблокировать", callback_data=f"admin:unblock:{user.user_id}"
        )
    else:
        action = InlineKeyboardButton(
            text="⛔ Заблокировать", callback_data=f"admin:block:{user.user_id}"
        )

    rows: list[list[InlineKeyboardButton]] = []
    for account in accounts[:10]:
        name = account.tg_name or account.tg_username or f"ID {account.tg_user_id}"
        mark = "✅" if account.is_active else "⏸"
        rows.append(
            [
                InlineKeyboardButton(
                    text=_admin_label(f"{mark} {name} · #{account.id}"),
                    callback_data=f"admin:account:{account.id}",
                )
            ]
        )

    rows.append([action])
    rows.append(
        [
            InlineKeyboardButton(
                text="🧹 Очистить кэш пользователя",
                callback_data=f"admin:clear:user:{user.user_id}",
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="⬅️ К пользователям", callback_data="admin:users:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_accounts_kb(
    accounts: list[AccountWithOwner], page: int, has_next: bool
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for account in accounts:
        name = account.tg_name or account.tg_username or f"ID {account.tg_user_id}"
        mark = "✅" if account.is_active else "⏸"
        rows.append(
            [
                InlineKeyboardButton(
                    text=_admin_label(
                        f"{mark} {name} · владелец {account.owner_user_id}"
                    ),
                    callback_data=f"admin:account:{account.id}",
                )
            ]
        )

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(text="⬅️", callback_data=f"admin:accounts:{page - 1}")
        )
    if has_next:
        nav.append(
            InlineKeyboardButton(text="➡️", callback_data=f"admin:accounts:{page + 1}")
        )
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="⬅️ В админку", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_account_kb(account: AccountWithOwner) -> InlineKeyboardMarkup:
    if account.is_active:
        toggle = InlineKeyboardButton(
            text="⏸ Остановить", callback_data=f"admin:stop:{account.id}"
        )
    else:
        toggle = InlineKeyboardButton(
            text="▶️ Запустить", callback_data=f"admin:start:{account.id}"
        )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [toggle],
            [
                InlineKeyboardButton(
                    text="🧹 Очистить кэш аккаунта",
                    callback_data=f"admin:clear:account:{account.id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🚪 Отвязать аккаунт",
                    callback_data=f"admin:unlink:{account.id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="👤 Владелец",
                    callback_data=f"admin:user:{account.owner_user_id}",
                )
            ],
            [InlineKeyboardButton(text="⬅️ К аккаунтам", callback_data="admin:accounts:0")],
        ]
    )


def admin_confirm_cache_kb(kind: str, target_id: int) -> InlineKeyboardMarkup:
    back = (
        f"admin:account:{target_id}"
        if kind == "account"
        else f"admin:user:{target_id}"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, очистить",
                    callback_data=f"admin:clear_yes:{kind}:{target_id}",
                )
            ],
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data=back)],
        ]
    )


def admin_confirm_unlink_kb(account_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Да, отвязать",
                    callback_data=f"admin:unlink_yes:{account_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Отмена", callback_data=f"admin:account:{account_id}"
                )
            ],
        ]
    )


def admin_broadcast_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📢 Отправить всем", callback_data="admin:broadcast_yes"
                )
            ],
            [InlineKeyboardButton(text="⬅️ Отмена", callback_data="admin:broadcast_no")],
        ]
    )


def admin_audit_kb(page: int, has_next: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(
            InlineKeyboardButton(text="⬅️", callback_data=f"admin:audit:{page - 1}")
        )
    if has_next:
        nav.append(
            InlineKeyboardButton(text="➡️", callback_data=f"admin:audit:{page + 1}")
        )
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton(text="⬅️ В админку", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

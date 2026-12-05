from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class UserRecord:
    """Пользователь бота (не путать с аккаунтом Telegram)."""

    user_id: int
    username: str | None = None
    first_name: str | None = None
    is_blocked: int = 0
    created_ts: int | None = None
    last_seen_ts: int | None = None


@dataclass(slots=True)
class Account:
    """Привязанный Telegram-аккаунт пользователя."""

    id: int
    owner_user_id: int
    tg_user_id: int | None
    tg_username: str | None
    tg_name: str | None
    is_active: int
    created_ts: int | None


@dataclass(slots=True)
class AccountWithOwner:
    """Аккаунт вместе с минимальными данными владельца (для админки)."""

    id: int
    owner_user_id: int
    tg_user_id: int | None
    tg_username: str | None
    tg_name: str | None
    is_active: int
    created_ts: int | None
    owner_username: str | None = None
    owner_first_name: str | None = None


@dataclass(slots=True)
class AuditEntry:
    """Запись журнала действий администраторов."""

    id: int
    admin_id: int
    action: str
    target: str | None
    details: str | None
    created_ts: int | None


@dataclass(slots=True)
class CachedMessage:
    """Сообщение, сохранённое в кэше в момент получения."""

    chat_id: int
    message_id: int
    sender_id: int | None
    sender_name: str | None
    sender_username: str | None
    date_ts: int | None
    text: str | None
    media_type: str | None
    file_path: str | None
    ttl_seconds: int | None
    ttl_notified: int = 0


@dataclass(slots=True)
class ChatInfo:
    """Минимальные сведения о чате, нужные для уведомления."""

    chat_id: int
    title: str | None
    username: str | None
    chat_type: str | None


@dataclass(slots=True)
class MessagePayload:
    """Всё, что нужно, чтобы показать удалённое/исчезнувшее сообщение."""

    chat_id: int
    chat_title: str | None
    chat_username: str | None
    message_id: int
    kind: str  # "deleted" | "ttl"
    sender_id: int | None = None
    sender_name: str | None = None
    sender_username: str | None = None
    date_ts: int | None = None
    text: str | None = None
    media_type: str | None = None
    file_path: str | None = None
    ttl_seconds: int | None = None

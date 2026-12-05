from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class MessagePayload:
    """Всё, что нужно, чтобы показать пользователю удалённое/исчезнувшее сообщение."""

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

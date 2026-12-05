from __future__ import annotations

import html
from datetime import datetime

from ..domain import MessagePayload

MEDIA_LABELS = {
    "photo": "фото",
    "video": "видео",
    "video_note": "видеосообщение (кружок)",
    "voice": "голосовое сообщение",
    "audio": "аудио",
    "sticker": "стикер",
    "animation": "GIF / анимация",
    "document": "файл",
    "poll": "опрос",
    "contact": "контакт",
    "geo": "геолокация",
    "venue": "место",
    "dice": "кубик",
}

MAX_TEXT = 3000


def esc(value: str | None) -> str:
    return html.escape(value or "", quote=False)


def truncate(text: str, limit: int = MAX_TEXT) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def fmt_dt(ts: int | None) -> str:
    if not ts:
        return "неизвестно"
    try:
        return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")
    except (OSError, OverflowError, ValueError):
        return "неизвестно"


def message_link(chat_id: int, username: str | None, message_id: int) -> str | None:
    if username:
        return f"https://t.me/{username}/{message_id}"
    cid = str(chat_id)
    if cid.startswith("-100") and len(cid) > 4:
        return f"https://t.me/c/{cid[4:]}/{message_id}"
    return None


def build_notification(p: MessagePayload) -> str:
    if p.kind == "ttl":
        header = "⏳ <b>Исчезающее сообщение</b>"
    else:
        header = "🗑 <b>Удалённое сообщение</b>"

    lines = [header]

    chat_title = esc(p.chat_title) or "неизвестный чат"
    link = message_link(p.chat_id, p.chat_username, p.message_id)
    if link:
        chat_title = f'<a href="{link}">{chat_title}</a>'
    lines.append(f"💬 Чат: {chat_title} <code>{p.chat_id}</code>")

    if p.sender_name or p.sender_id:
        sender = esc(p.sender_name) or "неизвестный"
        extras: list[str] = []
        if p.sender_username:
            extras.append(f"@{esc(p.sender_username)}")
        if p.sender_id:
            extras.append(f"<code>{p.sender_id}</code>")
        suffix = f" ({', '.join(extras)})" if extras else ""
        lines.append(f"👤 От: {sender}{suffix}")

    lines.append(f"🕐 Отправлено: {fmt_dt(p.date_ts)}")

    if p.media_type:
        label = MEDIA_LABELS.get(p.media_type, p.media_type)
        lines.append(f"📎 Тип: {label}")

    if p.kind == "ttl" and p.ttl_seconds:
        lines.append(f"⏱ Таймер: {p.ttl_seconds} сек.")

    if p.text:
        lines.append("")
        lines.append(f"<blockquote>{esc(truncate(p.text))}</blockquote>")

    if p.media_type and not p.file_path:
        lines.append("")
        lines.append("⚠️ Медиафайл не сохранён: слишком большой или уже недоступен.")

    return "\n".join(lines)

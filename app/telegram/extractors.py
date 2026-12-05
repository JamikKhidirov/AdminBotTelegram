from __future__ import annotations

from telethon import utils
from telethon.tl.types import Channel, Chat, Message, User


def display_name(entity: object | None) -> str | None:
    if entity is None:
        return None
    try:
        name = utils.get_display_name(entity)
    except Exception:
        name = None
    if not name:
        name = getattr(entity, "title", None) or getattr(entity, "first_name", None)
    return str(name).strip() or None


def entity_username(entity: object | None) -> str | None:
    value = getattr(entity, "username", None)
    return str(value) if value else None


def detect_media(message: Message) -> str | None:
    if message.photo:
        return "photo"
    if message.video_note:
        return "video_note"
    # Стикеры и GIF проверяем раньше video: видео-стикеры и анимации
    # тоже содержат DocumentAttributeVideo.
    if message.sticker:
        return "sticker"
    if message.gif:
        return "animation"
    if message.voice:
        return "voice"
    if message.audio:
        return "audio"
    if message.video:
        return "video"
    if message.document:
        return "document"
    if message.poll:
        return "poll"
    if message.contact:
        return "contact"
    # venue проверяем раньше geo: message.geo возвращает и MessageMediaVenue
    if message.venue:
        return "venue"
    if message.geo:
        return "geo"
    if message.dice:
        return "dice"
    return None


def media_ttl(message: Message) -> int | None:
    ttl = getattr(message.media, "ttl_seconds", None)
    try:
        return int(ttl) if ttl else None
    except (TypeError, ValueError):
        return None


def special_text(message: Message) -> str | None:
    """Текст для типов, у которых нет обычного текста/подписи."""
    if message.poll:
        poll = message.poll.poll
        lines = [f"Опрос: {poll.question}"]
        for answer in poll.answers:
            lines.append(f"• {answer.text}")
        return "\n".join(lines)
    if message.contact:
        contact = message.contact
        name = " ".join(part for part in (contact.first_name, contact.last_name) if part)
        return f"Контакт: {name}\nТелефон: +{contact.phone_number}"
    if message.venue:
        venue = message.venue
        return f"Место: {venue.title}\nАдрес: {venue.address}\n{venue.geo.lat}, {venue.geo.long}"
    if message.geo:
        return f"Геолокация: {message.geo.lat}, {message.geo.long}"
    if message.dice:
        return f"Кубик: {message.dice.emoticon} = {message.dice.value}"
    if message.web_preview:
        preview = message.web_preview
        title = preview.title or preview.site_name or ""
        return f"Ссылка: {title}\n{preview.url}".strip()
    return None


def chat_type(entity: object | None) -> str | None:
    if isinstance(entity, User):
        return "user"
    if isinstance(entity, Channel):
        return "supergroup" if getattr(entity, "megagroup", False) else "channel"
    if isinstance(entity, Chat):
        return "group"
    return None

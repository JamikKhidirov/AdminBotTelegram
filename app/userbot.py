from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from telethon import TelegramClient, events, utils
from telethon.errors import AuthKeyUnregisteredError, SessionPasswordNeededError
from telethon.tl.types import Channel, Chat, Message, MessageService, User

from . import db
from .config import settings
from .db import CachedMessage, ChatInfo
from .models import MessagePayload

if TYPE_CHECKING:
    from .notifier import Notifier

log = logging.getLogger(__name__)

MAX_DELETE_NOTIFY = 10
MAX_STORED_TEXT = 4096
DOWNLOADABLE_MEDIA = {
    "photo",
    "video",
    "video_note",
    "voice",
    "audio",
    "sticker",
    "animation",
    "document",
}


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


class Userbot:
    """Telethon-клиент, который живёт в аккаунте пользователя."""

    def __init__(self, notifier: "Notifier | None" = None) -> None:
        self.notifier = notifier
        self.client: TelegramClient | None = None
        self.me = None
        self.me_id: int | None = None
        self.authorized = False
        self.login_user_id: int | None = None

        self._pending_phone: str | None = None
        self._pending_hash: str | None = None
        self._handlers_installed = False
        self._client_lock = asyncio.Lock()
        self._download_sem = asyncio.Semaphore(3)

    # ------------------------------------------------------------------ connect

    async def _ensure_client(self) -> TelegramClient:
        if not settings.api_configured:
            raise RuntimeError(
                "API_ID/API_HASH не заданы. Получите их на https://my.telegram.org "
                "(API development tools) и впишите в .env"
            )
        async with self._client_lock:
            if self.client is not None and self.client.is_connected():
                return self.client
            if self.client is None:
                self.client = TelegramClient(
                    str(settings.session_path),
                    settings.api_id,
                    settings.api_hash,
                    device_model="DeletedSaver",
                    system_version="Windows 10",
                    app_version="1.0",
                    lang_code="ru",
                    connection_retries=5,
                    retry_delay=2,
                    auto_reconnect=True,
                    request_retries=5,
                )
            await self.client.connect()
            return self.client

    async def ensure_ready(self) -> None:
        if not settings.api_configured:
            return
        client = await self._ensure_client()
        try:
            authorized = await client.is_user_authorized()
        except AuthKeyUnregisteredError:
            log.warning("Сессия отозвана, удаляю файл сессии")
            was_authorized = self.authorized
            await self._drop_session()
            if was_authorized:
                await self._notify_session_lost()
            return
        if not authorized:
            was_authorized = self.authorized
            self.authorized = False
            self.me = None
            self.me_id = None
            if was_authorized:
                await self._notify_session_lost()
            return

        self.authorized = True
        if self.me is None:
            self.me = await client.get_me()
            self.me_id = self.me.id if self.me else None
        self._install_handlers()

    def _install_handlers(self) -> None:
        if self._handlers_installed or self.client is None:
            return
        self.client.add_event_handler(self._on_new_message, events.NewMessage())
        self.client.add_event_handler(self._on_deleted, events.MessageDeleted())
        self._handlers_installed = True
        log.info("Обработчики удалённых сообщений установлены")

    async def _notify_session_lost(self) -> None:
        if self.notifier is not None:
            await self.notifier.notify_text(
                "⚠️ <b>Сессия Telegram больше недействительна.</b>\n\n"
                "Похоже, вы вышли из аккаунта в «Активных сеансах» или Telegram отозвал ключ.\n"
                "Привяжите аккаунт заново: /login"
            )

    async def supervisor(self, interval: int = 60) -> None:
        while True:
            try:
                await self.ensure_ready()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Нет связи с Telegram, повтор через %s сек.", interval)
            await asyncio.sleep(interval)

    async def close(self) -> None:
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None
            self._handlers_installed = False

    # -------------------------------------------------------------------- login

    async def send_code(self, phone: str) -> None:
        client = await self._ensure_client()
        sent = await client.send_code_request(phone)
        self._pending_phone = phone
        self._pending_hash = getattr(sent, "phone_code_hash", None)

    async def sign_in(self, code: str) -> bool:
        """True — вошли. False — нужен пароль двухфакторки."""
        client = await self._ensure_client()
        if not self._pending_phone:
            raise RuntimeError("Сначала отправьте номер телефона (/login)")
        try:
            await client.sign_in(
                phone=self._pending_phone,
                code=code,
                phone_code_hash=self._pending_hash,
            )
        except SessionPasswordNeededError:
            return False
        await self._after_login()
        return True

    async def sign_in_password(self, password: str) -> None:
        client = await self._ensure_client()
        await client.sign_in(password=password)
        await self._after_login()

    async def _after_login(self) -> None:
        self._pending_phone = None
        self._pending_hash = None
        self.authorized = True
        assert self.client is not None
        self.me = await self.client.get_me()
        self.me_id = self.me.id if self.me else None
        self._install_handlers()
        log.info("Аккаунт привязан: id=%s", self.me_id)

    async def logout(self) -> None:
        async with self._client_lock:
            if self.client is not None:
                try:
                    await self.client.log_out()
                except Exception:
                    log.exception("Не удалось выполнить log_out")
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
            self.client = None
            self._handlers_installed = False
            self.authorized = False
            self.me = None
            self.me_id = None
            self._pending_phone = None
            self._pending_hash = None
        self._remove_session_files()
        log.info("Аккаунт отвязан")

    async def _drop_session(self) -> None:
        async with self._client_lock:
            if self.client is not None:
                try:
                    await self.client.disconnect()
                except Exception:
                    pass
            self.client = None
            self._handlers_installed = False
            self.authorized = False
            self.me = None
            self.me_id = None
        self._remove_session_files()

    @staticmethod
    def _remove_session_files() -> None:
        for suffix in ("", ".session", ".session-journal"):
            path = Path(str(settings.session_path) + suffix)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("Не удалось удалить файл сессии %s", path)

    # ------------------------------------------------------------------- events

    async def _on_new_message(self, event: events.NewMessage.Event) -> None:
        try:
            await self._cache_message(event.message)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Ошибка кэширования сообщения")

    async def _cache_message(self, message: Message | None) -> None:
        if message is None or isinstance(message, MessageService):
            return
        chat_id = message.chat_id
        if chat_id is None:
            return

        chat = message.chat
        title = display_name(chat)
        username = entity_username(chat)
        ctype = chat_type(chat)
        await db.upsert_chat(chat_id, title, username, ctype)

        sender = message.sender
        sender_name = display_name(sender)
        sender_username = entity_username(sender)
        if sender_name is None and getattr(message, "post_author", None):
            sender_name = message.post_author

        media_type = detect_media(message)
        ttl = media_ttl(message)
        text = message.message or special_text(message)
        if text:
            text = text[:MAX_STORED_TEXT]

        notify_own = await db.get_bool("notify_own", False)
        file_path: str | None = None
        if (
            media_type in DOWNLOADABLE_MEDIA
            and settings.download_media
            and (not message.out or notify_own)
        ):
            file_path = await self._download(message, chat_id)

        await db.save_message(
            CachedMessage(
                chat_id=chat_id,
                message_id=message.id,
                sender_id=message.sender_id,
                sender_name=sender_name,
                sender_username=sender_username,
                date_ts=int(message.date.timestamp()) if message.date else None,
                text=text,
                media_type=media_type,
                file_path=file_path,
                ttl_seconds=ttl,
            )
        )

        # «Одноразовые» сообщения: уведомляем сразу, пока контент ещё доступен.
        if ttl and not message.out and self.notifier is not None:
            if await db.get_bool("notify_ttl", settings.notify_ttl):
                row = await db.get_message(chat_id, message.id)
                if row is not None and not row.ttl_notified:
                    await db.mark_ttl_notified(chat_id, message.id)
                    await self.notifier.notify(
                        self._payload(
                            row,
                            ChatInfo(chat_id, title, username, ctype),
                            message.id,
                            kind="ttl",
                        )
                    )

    async def _download(self, message: Message, chat_id: int) -> str | None:
        max_bytes = settings.max_media_mb * 1024 * 1024
        size = getattr(getattr(message, "file", None), "size", None) or 0
        if size and size > max_bytes:
            log.info(
                "Пропускаю медиа %s/%s: %s > %s МБ",
                chat_id,
                message.id,
                size,
                settings.max_media_mb,
            )
            return None

        dest_dir = settings.media_dir / str(chat_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        async with self._download_sem:
            try:
                result = await message.download_media(file=str(dest_dir / str(message.id)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Не удалось скачать медиа %s/%s: %s", chat_id, message.id, exc)
                return None
        return str(result) if result else None

    async def _on_deleted(self, event: events.MessageDeleted.Event) -> None:
        try:
            await self._handle_deleted(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Ошибка обработки удалённых сообщений")

    async def _handle_deleted(self, event: events.MessageDeleted.Event) -> None:
        # В событии MessageDeleted поля называются deleted_ids (не message_ids).
        ids = list(dict.fromkeys(getattr(event, "deleted_ids", None) or []))
        if not ids:
            return

        chat_id = event.chat_id

        # Личные чаты и обычные группы: Telegram не передаёт chat_id.
        # message_id уникален в рамках аккаунта, поэтому ищем чат по кэшу.
        if chat_id is None:
            found = await db.get_messages_by_ids(ids)
            grouped: dict[int, list[int]] = {}
            for message_id, row in found.items():
                grouped.setdefault(row.chat_id, []).append(message_id)

            for found_chat_id, chat_message_ids in grouped.items():
                chat = await self._chat_info(found_chat_id)
                await self._notify_deleted(chat, chat_message_ids, found)

            missing = len(ids) - len(found)
            if missing > 0:
                log.info(
                    "Удалено %d сообщ. вне кэша — чат определить нельзя (бот не видел их)",
                    missing,
                )
            return

        chat = await self._chat_info(chat_id)
        rows = await db.get_messages(chat_id, ids)
        await self._notify_deleted(chat, ids, rows)

    async def _notify_deleted(
        self,
        chat: ChatInfo,
        ids: list[int],
        rows: dict[int, CachedMessage],
    ) -> None:
        notify_own = await db.get_bool("notify_own", False)
        sent = 0

        for index, message_id in enumerate(ids):
            row = rows.get(message_id)

            # Об «исчезающем» сообщении уже уведомили при получении.
            if row is not None and row.ttl_notified:
                continue
            if (
                row is not None
                and self.me_id is not None
                and row.sender_id == self.me_id
                and not notify_own
            ):
                continue

            if sent >= MAX_DELETE_NOTIFY:
                remaining = len(ids) - index
                if self.notifier is not None:
                    await self.notifier.notify_many(chat.title, remaining)
                break

            if self.notifier is not None:
                await self.notifier.notify(self._payload(row, chat, message_id, kind="deleted"))
            await db.log_deleted(chat.chat_id, message_id)
            sent += 1
            await asyncio.sleep(0.3)

    async def _chat_info(self, chat_id: int) -> ChatInfo:
        cached = await db.get_chat(chat_id)
        if cached is not None and cached.title:
            return cached

        entity = None
        if self.client is not None:
            try:
                entity = await self.client.get_entity(chat_id)
            except Exception:
                entity = None

        if entity is None:
            return cached or ChatInfo(chat_id, None, None, None)

        title = display_name(entity)
        username = entity_username(entity)
        ctype = chat_type(entity)
        await db.upsert_chat(chat_id, title, username, ctype)
        return ChatInfo(chat_id, title, username, ctype)

    @staticmethod
    def _payload(
        row: CachedMessage | None,
        chat: ChatInfo,
        message_id: int,
        kind: str,
    ) -> MessagePayload:
        return MessagePayload(
            chat_id=chat.chat_id,
            chat_title=chat.title,
            chat_username=chat.username,
            message_id=message_id,
            kind=kind,
            sender_id=row.sender_id if row else None,
            sender_name=row.sender_name if row else None,
            sender_username=row.sender_username if row else None,
            date_ts=row.date_ts if row else None,
            text=row.text if row else None,
            media_type=row.media_type if row else None,
            file_path=row.file_path if row else None,
            ttl_seconds=row.ttl_seconds if row else None,
        )

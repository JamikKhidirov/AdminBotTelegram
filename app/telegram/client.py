from __future__ import annotations

import asyncio
import logging

from telethon import TelegramClient, events
from telethon.errors import AuthKeyUnregisteredError
from telethon.tl.types import Message, MessageService

from ..config import settings
from ..domain import Account, CachedMessage, ChatInfo, MessagePayload
from ..notifications.notifier import Notifier
from ..storage import database as db
from .extractors import chat_type, detect_media, display_name, entity_username, media_ttl, special_text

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


class AccountClient:
    """Один привязанный Telegram-аккаунт: кэш, медиа и события удаления."""

    def __init__(self, account: Account, client: TelegramClient, notifier: Notifier) -> None:
        self.account = account
        self.account_id = account.id
        self.owner_user_id = account.owner_user_id
        self.client = client
        self.notifier = notifier
        self.me = None
        self.me_id = account.tg_user_id
        self.invalid = False

        self._handlers_installed = False
        self._download_sem = asyncio.Semaphore(3)

    # ------------------------------------------------------------------ lifecycle

    def install_handlers(self) -> None:
        if self._handlers_installed:
            return
        self.client.add_event_handler(self._on_new_message, events.NewMessage())
        self.client.add_event_handler(self._on_deleted, events.MessageDeleted())
        self._handlers_installed = True

    async def ensure_connected(self) -> None:
        if not self.client.is_connected():
            await self.client.connect()

    async def close(self) -> None:
        try:
            await self.client.disconnect()
        except Exception:
            pass

    async def _session_lost(self) -> None:
        if self.invalid:
            return
        self.invalid = True
        log.warning("Сессия аккаунта %s больше недействительна", self.account_id)
        await db.set_account_active(self.account_id, False)
        await self.notifier.notify_text(
            self.owner_user_id,
            "⚠️ <b>Один из ваших аккаунтов отвязался.</b>\n\n"
            "Telegram отозвал сессию (выход в «Активных сеансах» или смена ключа).\n"
            "Привяжите аккаунт заново: /accounts",
        )

    # ------------------------------------------------------------------- events

    async def _on_new_message(self, event: events.NewMessage.Event) -> None:
        try:
            await self._cache_message(event.message)
        except asyncio.CancelledError:
            raise
        except AuthKeyUnregisteredError:
            await self._session_lost()
        except Exception:
            log.exception("Ошибка кэширования сообщения (аккаунт %s)", self.account_id)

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
        await db.upsert_chat(self.account_id, chat_id, title, username, ctype)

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

        download = await db.get_user_bool(
            self.owner_user_id, "download_media", settings.download_media
        )
        notify_own = await db.get_user_bool(self.owner_user_id, "notify_own", False)
        file_path: str | None = None
        if (
            media_type in DOWNLOADABLE_MEDIA
            and download
            and (not message.out or notify_own)
        ):
            file_path = await self._download(message, chat_id)

        await db.save_message(
            self.account_id,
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
            ),
        )

        # «Одноразовые» сообщения: уведомляем сразу, пока контент ещё доступен.
        if ttl and not message.out:
            if await db.get_user_bool(self.owner_user_id, "notify_ttl", settings.notify_ttl):
                row = await db.get_message(self.account_id, chat_id, message.id)
                if row is not None and not row.ttl_notified:
                    await db.mark_ttl_notified(self.account_id, chat_id, message.id)
                    await self.notifier.notify(
                        self.owner_user_id,
                        self._payload(
                            row,
                            ChatInfo(chat_id, title, username, ctype),
                            message.id,
                            kind="ttl",
                        ),
                    )

    async def _download(self, message: Message, chat_id: int) -> str | None:
        max_bytes = settings.max_media_mb * 1024 * 1024
        size = getattr(getattr(message, "file", None), "size", None) or 0
        if size and size > max_bytes:
            log.info(
                "Пропускаю медиа %s/%s/%s: %s > %s МБ",
                self.account_id,
                chat_id,
                message.id,
                size,
                settings.max_media_mb,
            )
            return None

        dest_dir = settings.media_dir / str(self.account_id) / str(chat_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        async with self._download_sem:
            try:
                result = await message.download_media(file=str(dest_dir / str(message.id)))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning(
                    "Не удалось скачать медиа %s/%s/%s: %s",
                    self.account_id,
                    chat_id,
                    message.id,
                    exc,
                )
                return None
        return str(result) if result else None

    async def _on_deleted(self, event: events.MessageDeleted.Event) -> None:
        try:
            await self._handle_deleted(event)
        except asyncio.CancelledError:
            raise
        except AuthKeyUnregisteredError:
            await self._session_lost()
        except Exception:
            log.exception("Ошибка обработки удалённых (аккаунт %s)", self.account_id)

    async def _handle_deleted(self, event: events.MessageDeleted.Event) -> None:
        # В событии MessageDeleted поля называются deleted_ids (не message_ids).
        ids = list(dict.fromkeys(getattr(event, "deleted_ids", None) or []))
        if not ids:
            return

        chat_id = event.chat_id

        # Личные чаты и обычные группы: Telegram не передаёт chat_id.
        # message_id уникален в рамках аккаунта, поэтому ищем чат по кэшу.
        if chat_id is None:
            found = await db.get_messages_by_ids(self.account_id, ids)
            grouped: dict[int, list[int]] = {}
            for message_id, row in found.items():
                grouped.setdefault(row.chat_id, []).append(message_id)

            for found_chat_id, chat_message_ids in grouped.items():
                chat = await self._chat_info(found_chat_id)
                await self._notify_deleted(chat, chat_message_ids, found)

            missing = len(ids) - len(found)
            if missing > 0:
                log.info(
                    "Аккаунт %s: удалено %d сообщ. вне кэша — чат определить нельзя",
                    self.account_id,
                    missing,
                )
            return

        chat = await self._chat_info(chat_id)
        rows = await db.get_messages(self.account_id, chat_id, ids)
        await self._notify_deleted(chat, ids, rows)

    async def _notify_deleted(
        self,
        chat: ChatInfo,
        ids: list[int],
        rows: dict[int, CachedMessage],
    ) -> None:
        notify_own = await db.get_user_bool(self.owner_user_id, "notify_own", False)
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
                await self.notifier.notify_many(self.owner_user_id, chat.title, remaining)
                break

            await self.notifier.notify(
                self.owner_user_id, self._payload(row, chat, message_id, kind="deleted")
            )
            await db.log_deleted(self.account_id, chat.chat_id, message_id)
            sent += 1
            await asyncio.sleep(0.3)

    async def _chat_info(self, chat_id: int) -> ChatInfo:
        cached = await db.get_chat(self.account_id, chat_id)
        if cached is not None and cached.title:
            return cached

        entity = None
        try:
            entity = await self.client.get_entity(chat_id)
        except Exception:
            entity = None

        if entity is None:
            return cached or ChatInfo(chat_id, None, None, None)

        title = display_name(entity)
        username = entity_username(entity)
        ctype = chat_type(entity)
        await db.upsert_chat(self.account_id, chat_id, title, username, ctype)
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

from __future__ import annotations

import asyncio
import html
import logging
import re
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import FSInputFile, LinkPreviewOptions

from ..domain import MessagePayload
from ..utils import human_size
from .formatters import build_notification

log = logging.getLogger(__name__)

# Bot API при отправке файла с компьютера: ~50 МБ. Оставляем небольшой запас.
BOT_API_UPLOAD_LIMIT = 49 * 1024 * 1024


class Notifier:
    """Отправляет уведомления владельцу конкретного аккаунта."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def notify(self, target_id: int, payload: MessagePayload) -> None:
        if not target_id:
            return

        text = build_notification(payload)
        try:
            await self._send_text(target_id, text)
        except TelegramForbiddenError:
            log.warning("Пользователь %s заблокировал бота", target_id)
            return
        except Exception:
            log.exception("Не удалось отправить текстовое уведомление")
            return

        if payload.file_path:
            await self._send_media(target_id, payload)

    async def notify_many(self, target_id: int, chat_title: str | None, count: int) -> None:
        if not target_id or count <= 0:
            return
        title = chat_title or "чат"
        await self._send_text(
            target_id,
            f"🗑 В чате <b>{_escape(title)}</b> удалено ещё <b>{count}</b> сообщ. "
            "(показываю максимум 10 за раз).",
        )

    async def notify_text(self, target_id: int, text: str) -> None:
        if not target_id:
            return
        try:
            await self._send_text(target_id, text)
        except Exception:
            log.exception("Не удалось отправить служебное сообщение")

    async def _send_text(self, target_id: int, text: str) -> None:
        try:
            await self.bot.send_message(
                target_id,
                text,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            await self.bot.send_message(
                target_id,
                text,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except TelegramBadRequest as exc:
            if "too long" in str(exc).lower():
                await self.bot.send_message(
                    target_id,
                    text[:4000] + "…",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
                return
            log.warning("HTML не принят Telegram (%s), отправляю простым текстом", exc)
            plain = html.unescape(re.sub(r"<[^>]+>", "", text))
            await self.bot.send_message(target_id, plain[:4000], parse_mode=None)

    async def _send_media(self, target_id: int, payload: MessagePayload) -> None:
        path = Path(payload.file_path or "")
        if not path.is_file():
            return

        size = path.stat().st_size
        if size > BOT_API_UPLOAD_LIMIT:
            await self._send_text(
                target_id,
                f"⚠️ Файл <code>{_escape(path.name)}</code> ({human_size(size)}) "
                "не отправлен: лимит Bot API при загрузке с компьютера ~50 МБ.",
            )
            return

        senders = {
            "photo": self.bot.send_photo,
            "video": self.bot.send_video,
            "animation": self.bot.send_animation,
            "voice": self.bot.send_voice,
            "audio": self.bot.send_audio,
            "video_note": self.bot.send_video_note,
            "sticker": self.bot.send_sticker,
            "document": self.bot.send_document,
        }
        sender = senders.get(payload.media_type or "", self.bot.send_document)

        try:
            await sender(target_id, FSInputFile(path))
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after + 1)
            try:
                await sender(target_id, FSInputFile(path))
            except Exception:
                log.exception("Не удалось отправить медиа после FloodWait")
        except TelegramForbiddenError:
            log.warning("Пользователь %s заблокировал бота", target_id)
        except TelegramBadRequest as exc:
            log.warning("Медиа не отправилось как %s (%s), пробую файлом", payload.media_type, exc)
            try:
                await self.bot.send_document(target_id, FSInputFile(path))
            except Exception:
                log.exception("Не удалось отправить медиа даже файлом")
                await self._send_text(
                    target_id, "⚠️ Медиафайл сохранён, но отправить его не получилось."
                )
        except Exception:
            log.exception("Не удалось отправить медиа")


def _escape(value: str) -> str:
    return html.escape(value, quote=False)

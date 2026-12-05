from __future__ import annotations

import html
import logging
import re
from pathlib import Path

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)

from . import db
from .config import settings
from .notifier import Notifier
from .userbot import Userbot

log = logging.getLogger(__name__)

router = Router(name="main")

PHONE_RE = re.compile(r"^\+?\d{7,15}$")
TOGGLE_DEFAULTS = {
    "download_media": settings.download_media,
    "notify_ttl": settings.notify_ttl,
    "notify_own": False,
}


class Login(StatesGroup):
    phone = State()
    code = State()
    password = State()


# --------------------------------------------------------------------- helpers


def esc(value: str | None) -> str:
    return html.escape(value or "", quote=False)


async def owner_id() -> int:
    if settings.owner_id:
        return settings.owner_id
    raw = await db.get_setting("owner_id")
    try:
        return int(raw) if raw else 0
    except ValueError:
        return 0


async def is_allowed(user_id: int) -> bool:
    owner = await owner_id()
    return owner == 0 or owner == user_id


async def denied(message: Message) -> bool:
    if await is_allowed(message.from_user.id):
        return False
    await message.answer("⛔ Этот бот приватный и привязан к другому аккаунту.")
    return True


async def cb_denied(callback: CallbackQuery) -> bool:
    if await is_allowed(callback.from_user.id):
        return False
    await callback.answer("⛔ Бот приватный", show_alert=True)
    return True


async def edit(callback: CallbackQuery, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as exc:
        if "not modified" in str(exc).lower():
            return
        log.warning("Не удалось изменить сообщение: %s", exc)
        await callback.message.answer(text, reply_markup=kb)


def main_kb(authorized: bool) -> InlineKeyboardMarkup:
    if authorized:
        rows = [
            [InlineKeyboardButton(text="📊 Статус", callback_data="status")],
            [InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings")],
            [InlineKeyboardButton(text="🚪 Отвязать аккаунт", callback_data="logout")],
        ]
    else:
        rows = [
            [InlineKeyboardButton(text="🔐 Привязать аккаунт", callback_data="login")],
        ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def start_text(userbot: Userbot) -> str:
    if userbot.authorized and userbot.me is not None:
        name = " ".join(
            part for part in (userbot.me.first_name, userbot.me.last_name) if part
        ) or "без имени"
        return (
            "👋 <b>Привет!</b>\n\n"
            f"✅ Аккаунт привязан: <b>{esc(name)}</b>\n"
            f"🆔 <code>{userbot.me.id}</code>\n\n"
            "Бот присылает сюда сообщения, которые удаляют в ваших чатах, "
            "а также «исчезающие» сообщения.\n\n"
            "Команды: /status · /settings · /help"
        )
    return (
        "👋 <b>Привет!</b>\n\n"
        "Этот бот следит за вашими чатами и присылает сюда удалённые сообщения: "
        "текст, фото, видео, голосовые, стикеры и другое.\n\n"
        "Чтобы начать, привяжите свой Telegram-аккаунт по кнопке ниже. "
        "Понадобится номер телефона, код из Telegram и пароль 2FA (если включён).\n\n"
        "🔒 Сессия хранится только на этом компьютере в папке <code>data/</code>."
    )


async def status_text(userbot: Userbot) -> str:
    stats = await db.stats()
    lines = ["📊 <b>Статус</b>", ""]
    if userbot.authorized and userbot.me is not None:
        name = " ".join(
            part for part in (userbot.me.first_name, userbot.me.last_name) if part
        ) or "без имени"
        username = f"@{esc(userbot.me.username)}" if userbot.me.username else "—"
        lines += [
            f"✅ Аккаунт: <b>{esc(name)}</b>",
            f"🔗 Username: {username}",
            f"🆔 ID: <code>{userbot.me.id}</code>",
        ]
    else:
        lines.append("❌ Аккаунт не привязан")

    lines += [
        "",
        f"💾 Сообщений в кэше: <b>{stats['messages']}</b>",
        f"💬 Чатов: <b>{stats['chats']}</b>",
        f"🗑 Удалений зафиксировано: <b>{stats['deleted']}</b>",
        "",
        f"📁 Кэш: {settings.cache_days} дн., медиа до {settings.max_media_mb} МБ",
    ]
    if not settings.api_configured:
        lines += ["", "⚠️ В <code>.env</code> не заданы API_ID и API_HASH — вход невозможен."]
    return "\n".join(lines)


async def settings_view() -> tuple[str, InlineKeyboardMarkup]:
    download = await db.get_bool("download_media", settings.download_media)
    notify_ttl = await db.get_bool("notify_ttl", settings.notify_ttl)
    notify_own = await db.get_bool("notify_own", False)

    def mark(value: bool) -> str:
        return "✅" if value else "❌"

    text = (
        "⚙️ <b>Настройки</b>\n\n"
        "Медиа скачивается сразу при получении — после удаления его уже не достать.\n"
        "«Исчезающие» сообщения приходят сразу, пока контент ещё доступен."
    )
    kb = InlineKeyboardMarkup(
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
    return text, kb


async def begin_login(
    message: Message, state: FSMContext, userbot: Userbot, user_id: int
) -> None:
    if not settings.api_configured:
        await message.answer(
            "⚠️ В файле <code>.env</code> не заданы <b>API_ID</b> и <b>API_HASH</b>.\n\n"
            "Получите их на https://my.telegram.org → API development tools, "
            "впишите в .env и перезапустите бота."
        )
        return
    if userbot.authorized:
        await message.answer("✅ Аккаунт уже привязан. Сначала отвяжите его командой /logout.")
        return
    if userbot.login_user_id not in (None, user_id):
        await message.answer("⏳ Другой пользователь уже проходит вход. Подождите.")
        return

    userbot.login_user_id = user_id
    await state.set_state(Login.phone)
    await message.answer(
        "📱 Отправьте номер телефона в международном формате:\n"
        "<code>+79991234567</code>\n\n"
        "Код придёт в приложение Telegram. /cancel — отмена."
    )


async def finish_login(
    message: Message, state: FSMContext, userbot: Userbot, notifier: Notifier
) -> None:
    await state.clear()
    userbot.login_user_id = None

    if not await owner_id():
        await db.set_setting("owner_id", str(message.from_user.id))
    notifier.owner_id = await owner_id()

    try:
        await userbot.ensure_ready()
    except Exception:
        log.exception("Не удалось доинициализировать клиент после входа")

    me = userbot.me
    name = " ".join(part for part in (me.first_name, me.last_name) if part) if me else ""
    username = f"@{esc(me.username)}" if me and me.username else "—"
    await message.answer(
        "✅ <b>Готово! Аккаунт привязан.</b>\n\n"
        f"👤 {esc(name) or 'без имени'} ({username})\n"
        f"🆔 <code>{me.id if me else '—'}</code>\n\n"
        "Теперь бот будет присылать сюда удалённые и исчезающие сообщения. "
        "Можно закрыть чат с ботом — он работает в фоне.",
        reply_markup=main_kb(True),
    )


# -------------------------------------------------------------------- commands


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, userbot: Userbot) -> None:
    if await denied(message):
        return
    await state.clear()
    await message.answer(await start_text(userbot), reply_markup=main_kb(userbot.authorized))


@router.message(Command("login"))
async def cmd_login(message: Message, state: FSMContext, userbot: Userbot) -> None:
    if await denied(message):
        return
    await begin_login(message, state, userbot, message.from_user.id)


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, userbot: Userbot) -> None:
    if await denied(message):
        return
    await state.clear()
    if userbot.login_user_id == message.from_user.id:
        userbot.login_user_id = None
    await message.answer("Отменено.", reply_markup=main_kb(userbot.authorized))


@router.message(Command("status"))
async def cmd_status(message: Message, userbot: Userbot) -> None:
    if await denied(message):
        return
    await message.answer(await status_text(userbot), reply_markup=main_kb(userbot.authorized))


@router.message(Command("settings"))
async def cmd_settings(message: Message, userbot: Userbot) -> None:
    if await denied(message):
        return
    text, kb = await settings_view()
    await message.answer(text, reply_markup=kb)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if await denied(message):
        return
    await message.answer(
        "🤖 <b>Как это работает</b>\n\n"
        "Бот входит в ваш аккаунт через официальный MTProto API (Telethon), "
        "кэширует входящие сообщения и медиа, а когда сообщение удаляют — "
        "присылает вам его копию.\n\n"
        "<b>Команды</b>\n"
        "/start — меню\n"
        "/status — статус и статистика\n"
        "/settings — настройки\n"
        "/login — привязать аккаунт\n"
        "/logout — отвязать аккаунт\n"
        "/cancel — отменить ввод\n\n"
        "⚠️ <b>Ограничения</b>\n"
        "• Секретные чаты Telegram недоступны через API — их бот не видит.\n"
        "• Telegram не сообщает, кто именно удалил сообщение — показываю автора.\n"
        "• Файлы больше ~50 МБ не отправляются через Bot API.\n"
        "• Сообщения, отправленные пока бот был выключен, в кэш не попадут.\n"
        "• Для работы компьютер (или сервер) с ботом должен быть включён."
    )


@router.message(Command("logout"))
async def cmd_logout(message: Message, userbot: Userbot) -> None:
    if await denied(message):
        return
    if not userbot.authorized:
        await message.answer("Аккаунт и так не привязан.", reply_markup=main_kb(False))
        return
    await message.answer(
        "Вы уверены, что хотите отвязать аккаунт? Бот перестанет видеть удалённые сообщения.",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Да, отвязать", callback_data="logout_yes")],
                [InlineKeyboardButton(text="⬅️ Отмена", callback_data="back")],
            ]
        ),
    )


# ------------------------------------------------------------------- callbacks


@router.callback_query(F.data == "login")
async def cb_login(
    callback: CallbackQuery, state: FSMContext, userbot: Userbot
) -> None:
    if await cb_denied(callback):
        return
    await callback.answer()
    await begin_login(callback.message, state, userbot, callback.from_user.id)


@router.callback_query(F.data == "status")
async def cb_status(callback: CallbackQuery, userbot: Userbot) -> None:
    if await cb_denied(callback):
        return
    await edit(callback, await status_text(userbot), main_kb(userbot.authorized))
    await callback.answer()


@router.callback_query(F.data == "settings")
async def cb_settings(callback: CallbackQuery) -> None:
    if await cb_denied(callback):
        return
    text, kb = await settings_view()
    await edit(callback, text, kb)
    await callback.answer()


@router.callback_query(F.data == "back")
async def cb_back(callback: CallbackQuery, state: FSMContext, userbot: Userbot) -> None:
    if await cb_denied(callback):
        return
    await state.clear()
    await edit(callback, await start_text(userbot), main_kb(userbot.authorized))
    await callback.answer()


@router.callback_query(F.data.startswith("toggle:"))
async def cb_toggle(callback: CallbackQuery) -> None:
    if await cb_denied(callback):
        return
    key = callback.data.split(":", 1)[1]
    if key not in TOGGLE_DEFAULTS:
        await callback.answer("Неизвестная настройка", show_alert=True)
        return
    current = await db.get_bool(key, TOGGLE_DEFAULTS[key])
    await db.set_bool(key, not current)
    text, kb = await settings_view()
    await edit(callback, text, kb)
    await callback.answer("Включено" if not current else "Выключено")


@router.callback_query(F.data == "cache_clear")
async def cb_cache_clear(callback: CallbackQuery) -> None:
    if await cb_denied(callback):
        return
    files = await db.clear_cache()
    removed = 0
    for file_path in files:
        try:
            Path(file_path).unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    text, kb = await settings_view()
    await edit(callback, text, kb)
    await callback.answer(f"Кэш очищен. Удалено файлов: {removed}", show_alert=True)


@router.callback_query(F.data == "logout")
async def cb_logout(callback: CallbackQuery, userbot: Userbot) -> None:
    if await cb_denied(callback):
        return
    if not userbot.authorized:
        await callback.answer("Аккаунт не привязан", show_alert=True)
        return
    await edit(
        callback,
        "Вы уверены, что хотите отвязать аккаунт?",
        InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✅ Да, отвязать", callback_data="logout_yes")],
                [InlineKeyboardButton(text="⬅️ Отмена", callback_data="back")],
            ]
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "logout_yes")
async def cb_logout_yes(callback: CallbackQuery, userbot: Userbot) -> None:
    if await cb_denied(callback):
        return
    await callback.answer("Отвязываю…")
    await userbot.logout()
    await edit(
        callback,
        "🚪 Аккаунт отвязан. Сессия удалена с компьютера.\n\n"
        "Чтобы снова включить слежение, нажмите «Привязать аккаунт».",
        main_kb(False),
    )


# --------------------------------------------------------------- login states


@router.message(Login.phone)
async def login_phone(message: Message, state: FSMContext, userbot: Userbot) -> None:
    if await denied(message):
        return
    raw = (message.text or "").strip()
    phone = re.sub(r"[^\d+]", "", raw)
    if not PHONE_RE.fullmatch(phone):
        await message.answer("Не похоже на номер. Пример: <code>+79991234567</code>")
        return

    userbot.login_user_id = message.from_user.id
    try:
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        await userbot.send_code(phone)
    except FloodWaitError as exc:
        await message.answer(
            f"⏳ Telegram просит подождать <b>{exc.seconds}</b> сек. "
            "Потом отправьте номер ещё раз."
        )
        return
    except PhoneNumberInvalidError:
        await message.answer("❌ Telegram считает номер неверным. Проверьте формат: +79991234567")
        return
    except Exception as exc:
        log.exception("Ошибка send_code_request")
        await message.answer(
            f"❌ Не удалось отправить код: <code>{esc(str(exc))}</code>\n"
            "Проверьте API_ID/API_HASH и попробуйте /login заново."
        )
        await state.clear()
        userbot.login_user_id = None
        return

    await state.set_state(Login.code)
    await message.answer(
        "📨 Код отправлен в приложение Telegram.\n"
        "Введите его сюда (пробелы можно не убирать).\n\n"
        "Если код не пришёл — подождите и попробуйте /login снова."
    )


@router.message(Login.code)
async def login_code(
    message: Message, state: FSMContext, userbot: Userbot, notifier: Notifier
) -> None:
    if await denied(message):
        return
    code = re.sub(r"\D", "", message.text or "")
    if not code:
        await message.answer("Введите код цифрами.")
        return

    try:
        await message.delete()
    except Exception:
        pass

    try:
        ok = await userbot.sign_in(code)
    except SessionPasswordNeededError:
        ok = False
    except PhoneCodeInvalidError:
        await message.answer("❌ Неверный код. Попробуйте ещё раз.")
        return
    except PhoneCodeExpiredError:
        await state.set_state(Login.phone)
        await message.answer("⌛ Код истёк. Отправьте номер телефона заново.")
        return
    except FloodWaitError as exc:
        await message.answer(f"⏳ Подождите <b>{exc.seconds}</b> сек. и попробуйте снова.")
        return
    except Exception as exc:
        log.exception("Ошибка sign_in")
        await message.answer(
            f"❌ Ошибка входа: <code>{esc(str(exc))}</code>\nПопробуйте /login заново."
        )
        await state.clear()
        userbot.login_user_id = None
        return

    if ok:
        await finish_login(message, state, userbot, notifier)
    else:
        await state.set_state(Login.password)
        await message.answer(
            "🔐 На аккаунте включена двухфакторная аутентификация.\n"
            "Отправьте пароль 2FA (сообщение будет удалено)."
        )


@router.message(Login.password)
async def login_password(
    message: Message, state: FSMContext, userbot: Userbot, notifier: Notifier
) -> None:
    if await denied(message):
        return
    password = message.text or ""
    if not password:
        await message.answer("Отправьте пароль текстом.")
        return

    try:
        await message.delete()
    except Exception:
        pass

    try:
        await userbot.sign_in_password(password)
    except PasswordHashInvalidError:
        await message.answer("❌ Неверный пароль. Попробуйте ещё раз.")
        return
    except FloodWaitError as exc:
        await message.answer(f"⏳ Подождите <b>{exc.seconds}</b> сек. и попробуйте снова.")
        return
    except Exception as exc:
        log.exception("Ошибка sign_in_password")
        await message.answer(
            f"❌ Ошибка входа: <code>{esc(str(exc))}</code>\nПопробуйте /login заново."
        )
        await state.clear()
        userbot.login_user_id = None
        return

    await finish_login(message, state, userbot, notifier)


def build_router() -> Router:
    return router

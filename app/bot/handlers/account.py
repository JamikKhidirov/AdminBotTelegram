from __future__ import annotations

import logging
import re

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from telethon.errors import (
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
)

from ...config import settings
from ...storage import database as db
from ...telegram.manager import AccountManager
from ..access import is_admin
from ..keyboards import accounts_kb, main_kb
from ..states import Login
from ..views import esc

log = logging.getLogger(__name__)
router = Router(name="account")

PHONE_RE = re.compile(r"^\+?\d{7,15}$")


async def _begin(
    message: Message, state: FSMContext, manager: AccountManager, user_id: int
) -> None:
    if not settings.api_configured:
        await message.answer(
            "⚠️ В файле <code>.env</code> не заданы <b>API_ID</b> и <b>API_HASH</b>.\n\n"
            "Получите их на https://my.telegram.org → API development tools, "
            "впишите в .env и перезапустите бота."
        )
        return

    accounts = await db.list_accounts(user_id)
    if len(accounts) >= settings.max_accounts_per_user:
        await message.answer(
            f"Достигнут лимит: <b>{settings.max_accounts_per_user}</b> аккаунтов.\n"
            "Отвяжите один из них через /accounts."
        )
        return

    await state.set_state(Login.phone)
    await message.answer(
        "📱 Отправьте номер телефона в международном формате:\n"
        "<code>+79991234567</code>\n\n"
        "Код придёт в приложение Telegram. /cancel — отмена."
    )


@router.message(Command("login"))
async def cmd_login(message: Message, state: FSMContext, manager: AccountManager) -> None:
    await _begin(message, state, manager, message.from_user.id)


@router.callback_query(F.data == "login")
async def cb_login(callback: CallbackQuery, state: FSMContext, manager: AccountManager) -> None:
    await callback.answer()
    if callback.message is not None:
        await _begin(callback.message, state, manager, callback.from_user.id)


@router.message(Command("logout"))
async def cmd_logout(message: Message) -> None:
    accounts = await db.list_accounts(message.from_user.id)
    if not accounts:
        await message.answer("Аккаунт и так не привязан.")
        return
    await message.answer(
        "Выберите аккаунт, который нужно отвязать:",
        reply_markup=accounts_kb(accounts),
    )


@router.message(Login.phone)
async def login_phone(message: Message, state: FSMContext, manager: AccountManager) -> None:
    phone = re.sub(r"[^\d+]", "", message.text or "")
    if not PHONE_RE.fullmatch(phone):
        await message.answer("Не похоже на номер. Пример: <code>+79991234567</code>")
        return

    try:
        await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)
        await manager.send_code(message.from_user.id, phone)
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
        return

    await state.set_state(Login.code)
    await message.answer(
        "📨 Код отправлен в приложение Telegram.\n"
        "Введите его сюда (пробелы можно не убирать).\n\n"
        "Если код не пришёл — подождите и попробуйте /login снова."
    )


@router.message(Login.code)
async def login_code(message: Message, state: FSMContext, manager: AccountManager) -> None:
    code = re.sub(r"\D", "", message.text or "")
    if not code:
        await message.answer("Введите код цифрами.")
        return

    try:
        await message.delete()
    except Exception:
        pass

    try:
        ok = await manager.sign_in(message.from_user.id, code)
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
        return

    if ok:
        await _finish(message, state, manager)
    else:
        await state.set_state(Login.password)
        await message.answer(
            "🔐 На аккаунте включена двухфакторная аутентификация.\n"
            "Отправьте пароль 2FA (сообщение будет удалено)."
        )


@router.message(Login.password)
async def login_password(
    message: Message, state: FSMContext, manager: AccountManager
) -> None:
    password = message.text or ""
    if not password:
        await message.answer("Отправьте пароль текстом.")
        return

    try:
        await message.delete()
    except Exception:
        pass

    try:
        await manager.sign_in_password(message.from_user.id, password)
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
        return

    await _finish(message, state, manager)


async def _finish(message: Message, state: FSMContext, manager: AccountManager) -> None:
    await state.clear()
    user_id = message.from_user.id
    accounts = await db.list_accounts(user_id)
    await message.answer(
        "✅ <b>Готово! Аккаунт привязан.</b>\n\n"
        f"Всего аккаунтов: <b>{len(accounts)}</b>.\n"
        "Бот начнёт присылать удалённые и исчезающие сообщения. "
        "Чат можно закрыть — работа идёт в фоне.",
        reply_markup=main_kb(is_admin(user_id), bool(accounts)),
    )

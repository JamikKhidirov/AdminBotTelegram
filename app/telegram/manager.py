from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot
from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError
from telethon.sessions import StringSession

from ..config import settings
from ..core import security
from ..domain import Account, AccountWithOwner
from ..notifications.notifier import Notifier
from ..storage import database as db
from .client import AccountClient
from .extractors import display_name

log = logging.getLogger(__name__)


@dataclass(slots=True)
class PendingLogin:
    client: TelegramClient
    phone: str
    phone_code_hash: str | None


class AccountManager:
    """Держит Telethon-клиенты для всех привязанных аккаунтов.

    Каждый аккаунт изолирован: своя сессия, свой кэш (``account_id``) и
    уведомления только своему владельцу.
    """

    def __init__(self, bot: Bot, notifier: Notifier) -> None:
        self.bot = bot
        self.notifier = notifier
        self._clients: dict[int, AccountClient] = {}
        self._pending: dict[int, PendingLogin] = {}
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ lifecycle

    def _new_client(self, session: StringSession) -> TelegramClient:
        return TelegramClient(
            session,
            settings.api_id,
            settings.api_hash,
            device_model="DeletedSaver",
            system_version="1.0",
            app_version="1.0",
            lang_code="ru",
            connection_retries=5,
            retry_delay=2,
            auto_reconnect=True,
            request_retries=5,
        )

    async def start(self) -> None:
        for account in await db.list_active_accounts():
            try:
                await self.start_account(account)
            except Exception:
                log.exception("Не удалось запустить аккаунт %s", account.id)

    async def start_account(self, account: Account) -> AccountClient | None:
        async with self._lock:
            existing = self._clients.get(account.id)
            if existing is not None:
                return existing

        session_enc = await db.get_account_session(account.id)
        if not session_enc:
            await db.set_account_active(account.id, False)
            return None

        try:
            session = StringSession(security.decrypt(session_enc))
        except Exception:
            log.exception("Не удалось расшифровать сессию аккаунта %s", account.id)
            await db.set_account_active(account.id, False)
            return None

        client = self._new_client(session)
        try:
            await client.connect()
            if not await client.is_user_authorized():
                await db.set_account_active(account.id, False)
                await self.notifier.notify_text(
                    account.owner_user_id,
                    "⚠️ Сессия одного из аккаунтов недействительна. "
                    "Привяжите его заново: /accounts",
                )
                return None
            me = await client.get_me()
        except Exception:
            log.exception("Не удалось подключить аккаунт %s", account.id)
            await db.set_account_active(account.id, False)
            try:
                await client.disconnect()
            except Exception:
                pass
            return None

        account_client = AccountClient(account, client, self.notifier)
        account_client.me = me
        account_client.me_id = me.id if me else account.tg_user_id
        account_client.install_handlers()

        await db.update_account_profile(
            account.id,
            getattr(me, "username", None) if me else None,
            display_name(me) if me else None,
        )

        async with self._lock:
            if account.id in self._clients:
                try:
                    await client.disconnect()
                except Exception:
                    pass
                return self._clients[account.id]
            self._clients[account.id] = account_client

        log.info(
            "Аккаунт %s запущен (владелец %s, tg_id %s)",
            account.id,
            account.owner_user_id,
            account_client.me_id,
        )
        return account_client

    async def stop_account(self, account_id: int) -> None:
        async with self._lock:
            account_client = self._clients.pop(account_id, None)
        if account_client is not None:
            await account_client.close()
            log.info("Аккаунт %s остановлен", account_id)

    def health(self, account: Account | AccountWithOwner) -> str:
        """Состояние аккаунта без раскрытия сессии."""
        if not account.is_active:
            return "остановлен"
        client = self._clients.get(account.id)
        if client is None:
            return "не подключён"
        if client.invalid:
            return "сессия отозвана"
        try:
            connected = client.client.is_connected()
        except Exception:
            connected = False
        return "работает" if connected else "нет соединения"

    def active_clients_count(self) -> int:
        return len(self._clients)

    async def stop_owner_accounts(self, owner_user_id: int) -> None:
        for account in await db.list_accounts(owner_user_id):
            await self.stop_account(account.id)

    async def close_all(self) -> None:
        for account_id in list(self._clients):
            await self.stop_account(account_id)
        for owner_user_id in list(self._pending):
            await self.cancel_login(owner_user_id)

    async def supervisor(self, interval: int = 60) -> None:
        while True:
            try:
                active = await db.list_active_accounts()
                active_ids = {account.id for account in active}

                for account in active:
                    account_client = self._clients.get(account.id)
                    if account_client is None:
                        try:
                            await self.start_account(account)
                        except Exception:
                            log.exception("Ошибка запуска аккаунта %s", account.id)
                    elif account_client.invalid:
                        await self.stop_account(account.id)
                    else:
                        try:
                            await account_client.ensure_connected()
                        except Exception:
                            log.exception("Ошибка подключения аккаунта %s", account.id)

                for account_id in list(self._clients):
                    if account_id not in active_ids:
                        await self.stop_account(account_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Ошибка супервизора аккаунтов")
            await asyncio.sleep(interval)

    # --------------------------------------------------------------------- login

    async def send_code(self, owner_user_id: int, phone: str) -> None:
        await self.cancel_login(owner_user_id)
        client = self._new_client(StringSession())
        try:
            await client.connect()
            sent = await client.send_code_request(phone)
        except Exception:
            try:
                await client.disconnect()
            except Exception:
                pass
            raise
        self._pending[owner_user_id] = PendingLogin(
            client=client,
            phone=phone,
            phone_code_hash=getattr(sent, "phone_code_hash", None),
        )

    async def sign_in(self, owner_user_id: int, code: str) -> bool:
        """True — вошли. False — нужен пароль двухфакторки."""
        pending = self._pending.get(owner_user_id)
        if pending is None:
            raise RuntimeError("Сначала отправьте номер телефона (/accounts)")
        try:
            await pending.client.sign_in(
                phone=pending.phone,
                code=code,
                phone_code_hash=pending.phone_code_hash,
            )
        except SessionPasswordNeededError:
            return False
        await self._finalize(owner_user_id)
        return True

    async def sign_in_password(self, owner_user_id: int, password: str) -> None:
        pending = self._pending.get(owner_user_id)
        if pending is None:
            raise RuntimeError("Сначала отправьте номер телефона (/accounts)")
        await pending.client.sign_in(password=password)
        await self._finalize(owner_user_id)

    async def cancel_login(self, owner_user_id: int) -> None:
        pending = self._pending.pop(owner_user_id, None)
        if pending is not None:
            try:
                await pending.client.disconnect()
            except Exception:
                pass

    async def _finalize(self, owner_user_id: int) -> int:
        pending = self._pending.pop(owner_user_id)
        client = pending.client
        try:
            me = await client.get_me()
            if me is None:
                raise RuntimeError("Telegram не вернул данные аккаунта")
            session_enc = security.encrypt(StringSession.save(client.session))

            existing = await db.get_account_by_tg_user(me.id)
            if existing is not None and existing.owner_user_id != owner_user_id:
                raise RuntimeError(
                    "Этот Telegram-аккаунт уже привязан к другому пользователю бота."
                )
            if existing is not None:
                await db.update_account_session(existing.id, session_enc)
                account_id = existing.id
            else:
                account_id = await db.create_account(
                    owner_user_id=owner_user_id,
                    tg_user_id=me.id,
                    tg_username=getattr(me, "username", None),
                    tg_name=display_name(me),
                    session_enc=session_enc,
                )
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass

        account = await db.get_account(account_id)
        if account is not None:
            await self.start_account(account)
        log.info("Аккаунт %s привязан пользователем %s", account_id, owner_user_id)
        return account_id

    async def unlink_account(self, owner_user_id: int, account_id: int) -> bool:
        account = await db.get_account(account_id)
        if account is None or account.owner_user_id != owner_user_id:
            return False

        account_client = self._clients.get(account_id)
        if account_client is not None:
            try:
                await account_client.client.log_out()
            except Exception:
                log.exception("Не удалось выполнить log_out для аккаунта %s", account_id)

        await self.stop_account(account_id)
        files = await db.delete_account(account_id)
        for file_path in files:
            try:
                Path(file_path).unlink(missing_ok=True)
            except OSError:
                log.warning("Не удалось удалить файл %s", file_path)
        log.info("Аккаунт %s отвязан пользователем %s", account_id, owner_user_id)
        return True

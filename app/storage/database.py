from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Iterable

import aiosqlite

from ..domain import (
    Account,
    AccountWithOwner,
    AuditEntry,
    CachedMessage,
    ChatInfo,
    UserRecord,
)

_conn: aiosqlite.Connection | None = None
_write_lock = asyncio.Lock()

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id      INTEGER PRIMARY KEY,
    username     TEXT,
    first_name   TEXT,
    is_blocked   INTEGER NOT NULL DEFAULT 0,
    created_ts   INTEGER,
    last_seen_ts INTEGER
);

CREATE TABLE IF NOT EXISTS accounts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id INTEGER NOT NULL,
    tg_user_id    INTEGER,
    tg_username   TEXT,
    tg_name       TEXT,
    session_enc   TEXT NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_ts    INTEGER,
    UNIQUE (owner_user_id, tg_user_id)
);
CREATE INDEX IF NOT EXISTS idx_accounts_owner ON accounts(owner_user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_tg_unique
    ON accounts(tg_user_id) WHERE tg_user_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS messages (
    account_id     INTEGER NOT NULL,
    chat_id        INTEGER NOT NULL,
    message_id     INTEGER NOT NULL,
    sender_id      INTEGER,
    sender_name    TEXT,
    sender_username TEXT,
    date_ts        INTEGER,
    text           TEXT,
    media_type     TEXT,
    file_path      TEXT,
    ttl_seconds    INTEGER,
    ttl_notified   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_account_date ON messages(account_id, date_ts);

CREATE TABLE IF NOT EXISTS chats (
    account_id INTEGER NOT NULL,
    chat_id    INTEGER NOT NULL,
    title      TEXT,
    username   TEXT,
    chat_type  TEXT,
    updated_ts INTEGER,
    PRIMARY KEY (account_id, chat_id)
);

CREATE TABLE IF NOT EXISTS deleted (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER,
    chat_id    INTEGER,
    message_id INTEGER,
    deleted_ts INTEGER
);
CREATE INDEX IF NOT EXISTS idx_deleted_account ON deleted(account_id);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id INTEGER NOT NULL,
    key     TEXT NOT NULL,
    value   TEXT,
    PRIMARY KEY (user_id, key)
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS admin_audit (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id   INTEGER NOT NULL,
    action     TEXT NOT NULL,
    target     TEXT,
    details    TEXT,
    created_ts INTEGER
);
CREATE INDEX IF NOT EXISTS idx_admin_audit_ts ON admin_audit(created_ts);
"""

_LEGACY_TABLES = ("messages", "chats", "deleted", "settings")


async def init_db(path: Path) -> None:
    global _conn
    path.parent.mkdir(parents=True, exist_ok=True)
    _conn = await aiosqlite.connect(path)
    _conn.row_factory = aiosqlite.Row
    await _conn.execute("PRAGMA journal_mode=WAL")
    await _conn.execute("PRAGMA synchronous=NORMAL")

    cur = await _conn.execute("PRAGMA user_version")
    row = await cur.fetchone()
    await cur.close()
    version = int(row[0]) if row else 0

    if version < SCHEMA_VERSION:
        # Старая однопользовательская схема несовместима: кэш можно потерять,
        # сессии аккаунтов всё равно пришлось бы привязывать заново.
        for table in _LEGACY_TABLES:
            await _conn.execute(f"DROP TABLE IF EXISTS {table}")
        await _conn.executescript(SCHEMA)
        await _conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
    else:
        await _conn.executescript(SCHEMA)
    await _conn.commit()


async def close() -> None:
    global _conn
    if _conn is not None:
        await _conn.close()
        _conn = None


def _db() -> aiosqlite.Connection:
    if _conn is None:
        raise RuntimeError("База данных не инициализирована")
    return _conn


# ------------------------------------------------------------------- users


async def upsert_user(user_id: int, username: str | None, first_name: str | None) -> None:
    now = int(time.time())
    async with _write_lock:
        await _db().execute(
            """
            INSERT INTO users (user_id, username, first_name, is_blocked, created_ts, last_seen_ts)
            VALUES (?, ?, ?, 0, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                first_name = COALESCE(excluded.first_name, users.first_name),
                last_seen_ts = excluded.last_seen_ts
            """,
            (user_id, username, first_name, now, now),
        )
        await _db().commit()


async def get_user(user_id: int) -> UserRecord | None:
    cur = await _db().execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    row = await cur.fetchone()
    await cur.close()
    if not row:
        return None
    return _row_to_user(row)


async def set_user_blocked(user_id: int, blocked: bool) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE users SET is_blocked = ? WHERE user_id = ?",
            (1 if blocked else 0, user_id),
        )
        await _db().commit()


async def list_users(limit: int = 20, offset: int = 0) -> list[UserRecord]:
    cur = await _db().execute(
        "SELECT * FROM users ORDER BY last_seen_ts DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_user(row) for row in rows]


async def count_users() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM users")


async def get_user_blocked(user_id: int) -> bool:
    cur = await _db().execute("SELECT is_blocked FROM users WHERE user_id = ?", (user_id,))
    row = await cur.fetchone()
    await cur.close()
    return bool(row and row["is_blocked"])


async def count_blocked_users() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM users WHERE is_blocked = 1")


async def count_not_blocked_users() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM users WHERE is_blocked = 0")


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def search_users(term: str, limit: int = 20, offset: int = 0) -> list[UserRecord]:
    term = term.strip().lstrip("@")
    if not term:
        return []
    pattern = _like_pattern(term)
    cur = await _db().execute(
        """
        SELECT * FROM users
        WHERE CAST(user_id AS TEXT) LIKE ? ESCAPE '\\'
           OR COALESCE(username, '') LIKE ? ESCAPE '\\'
           OR COALESCE(first_name, '') LIKE ? ESCAPE '\\'
        ORDER BY last_seen_ts DESC
        LIMIT ? OFFSET ?
        """,
        (pattern, pattern, pattern, limit, offset),
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_user(row) for row in rows]


async def count_search_users(term: str) -> int:
    term = term.strip().lstrip("@")
    if not term:
        return 0
    pattern = _like_pattern(term)
    return await _scalar(
        """
        SELECT COUNT(*) AS c FROM users
        WHERE CAST(user_id AS TEXT) LIKE ? ESCAPE '\\'
           OR COALESCE(username, '') LIKE ? ESCAPE '\\'
           OR COALESCE(first_name, '') LIKE ? ESCAPE '\\'
        """,
        (pattern, pattern, pattern),
    )


# ---------------------------------------------------------------- accounts


async def create_account(
    owner_user_id: int,
    tg_user_id: int | None,
    tg_username: str | None,
    tg_name: str | None,
    session_enc: str,
) -> int:
    async with _write_lock:
        cur = await _db().execute(
            """
            INSERT INTO accounts
                (owner_user_id, tg_user_id, tg_username, tg_name, session_enc, is_active, created_ts)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (owner_user_id, tg_user_id, tg_username, tg_name, session_enc, int(time.time())),
        )
        await _db().commit()
        return int(cur.lastrowid)


async def get_account(account_id: int) -> Account | None:
    cur = await _db().execute("SELECT * FROM accounts WHERE id = ?", (account_id,))
    row = await cur.fetchone()
    await cur.close()
    return _row_to_account(row) if row else None


async def get_account_session(account_id: int) -> str | None:
    cur = await _db().execute("SELECT session_enc FROM accounts WHERE id = ?", (account_id,))
    row = await cur.fetchone()
    await cur.close()
    return row["session_enc"] if row else None


async def get_account_by_tg_user(tg_user_id: int) -> Account | None:
    cur = await _db().execute("SELECT * FROM accounts WHERE tg_user_id = ?", (tg_user_id,))
    row = await cur.fetchone()
    await cur.close()
    return _row_to_account(row) if row else None


async def list_accounts(owner_user_id: int) -> list[Account]:
    cur = await _db().execute(
        "SELECT * FROM accounts WHERE owner_user_id = ? ORDER BY id",
        (owner_user_id,),
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_account(row) for row in rows]


async def list_all_accounts() -> list[Account]:
    cur = await _db().execute("SELECT * FROM accounts ORDER BY id")
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_account(row) for row in rows]


_ACCOUNT_WITH_OWNER_SELECT = """
    SELECT a.id, a.owner_user_id, a.tg_user_id, a.tg_username, a.tg_name,
           a.is_active, a.created_ts,
           u.username AS owner_username, u.first_name AS owner_first_name
    FROM accounts a
    LEFT JOIN users u ON u.user_id = a.owner_user_id
"""


async def list_accounts_page(limit: int = 20, offset: int = 0) -> list[AccountWithOwner]:
    cur = await _db().execute(
        _ACCOUNT_WITH_OWNER_SELECT + " ORDER BY a.id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_account_with_owner(row) for row in rows]


async def get_account_with_owner(account_id: int) -> AccountWithOwner | None:
    cur = await _db().execute(
        _ACCOUNT_WITH_OWNER_SELECT + " WHERE a.id = ?",
        (account_id,),
    )
    row = await cur.fetchone()
    await cur.close()
    return _row_to_account_with_owner(row) if row else None


async def list_active_accounts() -> list[Account]:
    cur = await _db().execute(
        """
        SELECT a.* FROM accounts a
        LEFT JOIN users u ON u.user_id = a.owner_user_id
        WHERE a.is_active = 1 AND COALESCE(u.is_blocked, 0) = 0
        ORDER BY a.id
        """
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_account(row) for row in rows]


async def set_account_active(account_id: int, active: bool) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE accounts SET is_active = ? WHERE id = ?",
            (1 if active else 0, account_id),
        )
        await _db().commit()


async def update_account_profile(
    account_id: int, tg_username: str | None, tg_name: str | None
) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE accounts SET tg_username = COALESCE(?, tg_username), "
            "tg_name = COALESCE(?, tg_name) WHERE id = ?",
            (tg_username, tg_name, account_id),
        )
        await _db().commit()


async def update_account_session(account_id: int, session_enc: str) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE accounts SET session_enc = ?, is_active = 1 WHERE id = ?",
            (session_enc, account_id),
        )
        await _db().commit()


async def delete_account(account_id: int) -> list[str]:
    """Удаляет аккаунт и его данные, возвращает пути медиафайлов для стирания."""
    cur = await _db().execute(
        "SELECT file_path FROM messages WHERE account_id = ? AND file_path IS NOT NULL",
        (account_id,),
    )
    files = [row["file_path"] for row in await cur.fetchall()]
    await cur.close()
    async with _write_lock:
        await _db().execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        await _db().execute("DELETE FROM messages WHERE account_id = ?", (account_id,))
        await _db().execute("DELETE FROM chats WHERE account_id = ?", (account_id,))
        await _db().execute("DELETE FROM deleted WHERE account_id = ?", (account_id,))
        await _db().commit()
    return files


async def count_accounts() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM accounts")


async def count_active_accounts() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM accounts WHERE is_active = 1")


# ----------------------------------------------------------------- messages


async def save_message(account_id: int, msg: CachedMessage) -> None:
    async with _write_lock:
        await _db().execute(
            """
            INSERT INTO messages (account_id, chat_id, message_id, sender_id, sender_name,
                                  sender_username, date_ts, text, media_type, file_path,
                                  ttl_seconds, ttl_notified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account_id, chat_id, message_id) DO UPDATE SET
                text = excluded.text,
                media_type = excluded.media_type,
                file_path = COALESCE(excluded.file_path, messages.file_path),
                ttl_seconds = excluded.ttl_seconds
            """,
            (
                account_id,
                msg.chat_id,
                msg.message_id,
                msg.sender_id,
                msg.sender_name,
                msg.sender_username,
                msg.date_ts,
                msg.text,
                msg.media_type,
                msg.file_path,
                msg.ttl_seconds,
                msg.ttl_notified,
            ),
        )
        await _db().commit()


async def get_message(
    account_id: int, chat_id: int, message_id: int
) -> CachedMessage | None:
    cur = await _db().execute(
        "SELECT * FROM messages WHERE account_id = ? AND chat_id = ? AND message_id = ?",
        (account_id, chat_id, message_id),
    )
    row = await cur.fetchone()
    await cur.close()
    return _row_to_message(row) if row else None


async def get_messages(
    account_id: int, chat_id: int, message_ids: Iterable[int]
) -> dict[int, CachedMessage]:
    ids = list(dict.fromkeys(int(i) for i in message_ids))
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    cur = await _db().execute(
        f"SELECT * FROM messages WHERE account_id = ? AND chat_id = ? "
        f"AND message_id IN ({placeholders})",
        (account_id, chat_id, *ids),
    )
    rows = await cur.fetchall()
    await cur.close()
    return {row["message_id"]: _row_to_message(row) for row in rows}


async def get_messages_by_ids(
    account_id: int, message_ids: Iterable[int]
) -> dict[int, CachedMessage]:
    """Ищет сообщения по одному message_id внутри аккаунта.

    Telegram в ``UpdateDeleteMessages`` не передаёт chat_id, но message_id
    уникален в рамках аккаунта. Берём только записи из личных чатов и
    обычных групп, чтобы не спутать с сообщением канала с тем же id.
    """
    ids = list(dict.fromkeys(int(i) for i in message_ids))
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    cur = await _db().execute(
        f"""
        SELECT m.* FROM messages m
        LEFT JOIN chats c ON c.account_id = m.account_id AND c.chat_id = m.chat_id
        WHERE m.account_id = ?
          AND m.message_id IN ({placeholders})
          AND (c.chat_type IS NULL OR c.chat_type IN ('user', 'group'))
        ORDER BY m.date_ts DESC
        """,
        (account_id, *ids),
    )
    rows = await cur.fetchall()
    await cur.close()
    result: dict[int, CachedMessage] = {}
    for row in rows:
        result.setdefault(row["message_id"], _row_to_message(row))
    return result


async def mark_ttl_notified(account_id: int, chat_id: int, message_id: int) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE messages SET ttl_notified = 1 "
            "WHERE account_id = ? AND chat_id = ? AND message_id = ?",
            (account_id, chat_id, message_id),
        )
        await _db().commit()


async def upsert_chat(
    account_id: int,
    chat_id: int,
    title: str | None,
    username: str | None,
    chat_type: str | None,
) -> None:
    async with _write_lock:
        await _db().execute(
            """
            INSERT INTO chats (account_id, chat_id, title, username, chat_type, updated_ts)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(account_id, chat_id) DO UPDATE SET
                title = COALESCE(excluded.title, chats.title),
                username = COALESCE(excluded.username, chats.username),
                chat_type = COALESCE(excluded.chat_type, chats.chat_type),
                updated_ts = excluded.updated_ts
            """,
            (account_id, chat_id, title, username, chat_type, int(time.time())),
        )
        await _db().commit()


async def get_chat(account_id: int, chat_id: int) -> ChatInfo | None:
    cur = await _db().execute(
        "SELECT * FROM chats WHERE account_id = ? AND chat_id = ?", (account_id, chat_id)
    )
    row = await cur.fetchone()
    await cur.close()
    if not row:
        return None
    return ChatInfo(row["chat_id"], row["title"], row["username"], row["chat_type"])


async def log_deleted(account_id: int, chat_id: int, message_id: int) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO deleted (account_id, chat_id, message_id, deleted_ts) VALUES (?, ?, ?, ?)",
            (account_id, chat_id, message_id, int(time.time())),
        )
        await _db().commit()


# ----------------------------------------------------------------- settings


async def get_user_setting(user_id: int, key: str, default: str | None = None) -> str | None:
    cur = await _db().execute(
        "SELECT value FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key)
    )
    row = await cur.fetchone()
    await cur.close()
    return row["value"] if row else default


async def set_user_setting(user_id: int, key: str, value: str) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
            (user_id, key, value),
        )
        await _db().commit()


async def get_user_bool(user_id: int, key: str, default: bool) -> bool:
    raw = await get_user_setting(user_id, key)
    if raw is None:
        return default
    return raw == "1"


async def set_user_bool(user_id: int, key: str, value: bool) -> None:
    await set_user_setting(user_id, key, "1" if value else "0")


# ------------------------------------------------------------ bot settings


async def get_bot_setting(key: str, default: str | None = None) -> str | None:
    cur = await _db().execute("SELECT value FROM bot_settings WHERE key = ?", (key,))
    row = await cur.fetchone()
    await cur.close()
    return row["value"] if row else default


async def set_bot_setting(key: str, value: str) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await _db().commit()


async def get_bot_bool(key: str, default: bool = False) -> bool:
    raw = await get_bot_setting(key)
    if raw is None:
        return default
    return raw == "1"


async def set_bot_bool(key: str, value: bool) -> None:
    await set_bot_setting(key, "1" if value else "0")


# ------------------------------------------------------------- admin audit


async def log_admin_action(
    admin_id: int,
    action: str,
    target: str | None = None,
    details: str | None = None,
) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO admin_audit (admin_id, action, target, details, created_ts) "
            "VALUES (?, ?, ?, ?, ?)",
            (admin_id, action, target, details, int(time.time())),
        )
        await _db().commit()


async def list_admin_audit(limit: int = 20, offset: int = 0) -> list[AuditEntry]:
    cur = await _db().execute(
        "SELECT * FROM admin_audit ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    rows = await cur.fetchall()
    await cur.close()
    return [_row_to_audit(row) for row in rows]


async def count_admin_audit() -> int:
    return await _scalar("SELECT COUNT(*) AS c FROM admin_audit")


# ------------------------------------------------------------- maintenance


async def prune(days: int) -> list[str]:
    """Удаляет старые записи и возвращает пути файлов, которые надо стереть с диска."""
    cutoff = int(time.time()) - days * 86400
    cur = await _db().execute(
        "SELECT file_path FROM messages WHERE COALESCE(date_ts, 0) < ? AND file_path IS NOT NULL",
        (cutoff,),
    )
    files = [row["file_path"] for row in await cur.fetchall()]
    await cur.close()
    async with _write_lock:
        await _db().execute("DELETE FROM messages WHERE COALESCE(date_ts, 0) < ?", (cutoff,))
        await _db().execute("DELETE FROM deleted WHERE deleted_ts < ?", (cutoff,))
        await _db().commit()
    return files


async def clear_cache(account_id: int) -> list[str]:
    cur = await _db().execute(
        "SELECT file_path FROM messages WHERE account_id = ? AND file_path IS NOT NULL",
        (account_id,),
    )
    files = [row["file_path"] for row in await cur.fetchall()]
    await cur.close()
    async with _write_lock:
        await _db().execute("DELETE FROM messages WHERE account_id = ?", (account_id,))
        await _db().execute("DELETE FROM deleted WHERE account_id = ?", (account_id,))
        await _db().commit()
    return files


async def clear_accounts_cache(owner_user_id: int) -> list[str]:
    files: list[str] = []
    for account in await list_accounts(owner_user_id):
        files.extend(await clear_cache(account.id))
    return files


async def stats(account_id: int | None = None) -> dict[str, int]:
    if account_id is None:
        return {
            "messages": await _scalar("SELECT COUNT(*) AS c FROM messages"),
            "chats": await _scalar("SELECT COUNT(*) AS c FROM chats"),
            "deleted": await _scalar("SELECT COUNT(*) AS c FROM deleted"),
        }
    return {
        "messages": await _scalar(
            "SELECT COUNT(*) AS c FROM messages WHERE account_id = ?", (account_id,)
        ),
        "chats": await _scalar(
            "SELECT COUNT(*) AS c FROM chats WHERE account_id = ?", (account_id,)
        ),
        "deleted": await _scalar(
            "SELECT COUNT(*) AS c FROM deleted WHERE account_id = ?", (account_id,)
        ),
    }


# ------------------------------------------------------------------ helpers


async def _scalar(query: str, params: tuple = ()) -> int:
    cur = await _db().execute(query, params)
    row = await cur.fetchone()
    await cur.close()
    return int(row["c"]) if row else 0


def _row_to_user(row: aiosqlite.Row) -> UserRecord:
    return UserRecord(
        user_id=row["user_id"],
        username=row["username"],
        first_name=row["first_name"],
        is_blocked=row["is_blocked"],
        created_ts=row["created_ts"],
        last_seen_ts=row["last_seen_ts"],
    )


def _row_to_account(row: aiosqlite.Row) -> Account:
    return Account(
        id=row["id"],
        owner_user_id=row["owner_user_id"],
        tg_user_id=row["tg_user_id"],
        tg_username=row["tg_username"],
        tg_name=row["tg_name"],
        is_active=row["is_active"],
        created_ts=row["created_ts"],
    )


def _row_to_account_with_owner(row: aiosqlite.Row) -> AccountWithOwner:
    return AccountWithOwner(
        id=row["id"],
        owner_user_id=row["owner_user_id"],
        tg_user_id=row["tg_user_id"],
        tg_username=row["tg_username"],
        tg_name=row["tg_name"],
        is_active=row["is_active"],
        created_ts=row["created_ts"],
        owner_username=row["owner_username"],
        owner_first_name=row["owner_first_name"],
    )


def _row_to_audit(row: aiosqlite.Row) -> AuditEntry:
    return AuditEntry(
        id=row["id"],
        admin_id=row["admin_id"],
        action=row["action"],
        target=row["target"],
        details=row["details"],
        created_ts=row["created_ts"],
    )


def _row_to_message(row: aiosqlite.Row) -> CachedMessage:
    return CachedMessage(
        chat_id=row["chat_id"],
        message_id=row["message_id"],
        sender_id=row["sender_id"],
        sender_name=row["sender_name"],
        sender_username=row["sender_username"],
        date_ts=row["date_ts"],
        text=row["text"],
        media_type=row["media_type"],
        file_path=row["file_path"],
        ttl_seconds=row["ttl_seconds"],
        ttl_notified=row["ttl_notified"],
    )

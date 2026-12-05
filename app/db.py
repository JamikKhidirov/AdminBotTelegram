from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import aiosqlite

_conn: aiosqlite.Connection | None = None
_write_lock = asyncio.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    chat_id       INTEGER NOT NULL,
    message_id    INTEGER NOT NULL,
    sender_id     INTEGER,
    sender_name   TEXT,
    sender_username TEXT,
    date_ts       INTEGER,
    text          TEXT,
    media_type    TEXT,
    file_path     TEXT,
    ttl_seconds   INTEGER,
    ttl_notified  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, message_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_date ON messages(date_ts);

CREATE TABLE IF NOT EXISTS chats (
    chat_id    INTEGER PRIMARY KEY,
    title      TEXT,
    username   TEXT,
    chat_type  TEXT,
    updated_ts INTEGER
);

CREATE TABLE IF NOT EXISTS deleted (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    INTEGER,
    message_id INTEGER,
    deleted_ts INTEGER
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


@dataclass(slots=True)
class CachedMessage:
    chat_id: int
    message_id: int
    sender_id: int | None
    sender_name: str | None
    sender_username: str | None
    date_ts: int | None
    text: str | None
    media_type: str | None
    file_path: str | None
    ttl_seconds: int | None
    ttl_notified: int = 0


@dataclass(slots=True)
class ChatInfo:
    chat_id: int
    title: str | None
    username: str | None
    chat_type: str | None


async def init_db(path: Path) -> None:
    global _conn
    path.parent.mkdir(parents=True, exist_ok=True)
    _conn = await aiosqlite.connect(path)
    _conn.row_factory = aiosqlite.Row
    await _conn.execute("PRAGMA journal_mode=WAL")
    await _conn.execute("PRAGMA synchronous=NORMAL")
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


async def save_message(msg: CachedMessage) -> None:
    async with _write_lock:
        await _db().execute(
            """
            INSERT INTO messages (chat_id, message_id, sender_id, sender_name, sender_username,
                                  date_ts, text, media_type, file_path, ttl_seconds, ttl_notified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id, message_id) DO UPDATE SET
                text = excluded.text,
                media_type = excluded.media_type,
                file_path = COALESCE(excluded.file_path, messages.file_path),
                ttl_seconds = excluded.ttl_seconds
            """,
            (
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


async def get_message(chat_id: int, message_id: int) -> CachedMessage | None:
    cur = await _db().execute(
        "SELECT * FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
    )
    row = await cur.fetchone()
    await cur.close()
    return _row_to_message(row) if row else None


async def get_messages(chat_id: int, message_ids: Iterable[int]) -> dict[int, CachedMessage]:
    ids = list(dict.fromkeys(int(i) for i in message_ids))
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    cur = await _db().execute(
        f"SELECT * FROM messages WHERE chat_id = ? AND message_id IN ({placeholders})",
        (chat_id, *ids),
    )
    rows = await cur.fetchall()
    await cur.close()
    return {row["message_id"]: _row_to_message(row) for row in rows}


async def get_messages_by_ids(message_ids: Iterable[int]) -> dict[int, CachedMessage]:
    """Ищет сообщения по одному message_id (для личных чатов и обычных групп).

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
        LEFT JOIN chats c ON c.chat_id = m.chat_id
        WHERE m.message_id IN ({placeholders})
          AND (c.chat_type IS NULL OR c.chat_type IN ('user', 'group'))
        ORDER BY m.date_ts DESC
        """,
        tuple(ids),
    )
    rows = await cur.fetchall()
    await cur.close()
    result: dict[int, CachedMessage] = {}
    for row in rows:
        result.setdefault(row["message_id"], _row_to_message(row))
    return result


async def mark_ttl_notified(chat_id: int, message_id: int) -> None:
    async with _write_lock:
        await _db().execute(
            "UPDATE messages SET ttl_notified = 1 WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id),
        )
        await _db().commit()


async def delete_message(chat_id: int, message_id: int) -> None:
    async with _write_lock:
        await _db().execute(
            "DELETE FROM messages WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
        )
        await _db().commit()


async def upsert_chat(chat_id: int, title: str | None, username: str | None, chat_type: str | None) -> None:
    async with _write_lock:
        await _db().execute(
            """
            INSERT INTO chats (chat_id, title, username, chat_type, updated_ts)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                title = COALESCE(excluded.title, chats.title),
                username = COALESCE(excluded.username, chats.username),
                chat_type = COALESCE(excluded.chat_type, chats.chat_type),
                updated_ts = excluded.updated_ts
            """,
            (chat_id, title, username, chat_type, int(time.time())),
        )
        await _db().commit()


async def get_chat(chat_id: int) -> ChatInfo | None:
    cur = await _db().execute("SELECT * FROM chats WHERE chat_id = ?", (chat_id,))
    row = await cur.fetchone()
    await cur.close()
    if not row:
        return None
    return ChatInfo(row["chat_id"], row["title"], row["username"], row["chat_type"])


async def log_deleted(chat_id: int, message_id: int) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO deleted (chat_id, message_id, deleted_ts) VALUES (?, ?, ?)",
            (chat_id, message_id, int(time.time())),
        )
        await _db().commit()


async def get_setting(key: str, default: str | None = None) -> str | None:
    cur = await _db().execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = await cur.fetchone()
    await cur.close()
    return row["value"] if row else default


async def set_setting(key: str, value: str) -> None:
    async with _write_lock:
        await _db().execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await _db().commit()


async def get_bool(key: str, default: bool) -> bool:
    raw = await get_setting(key)
    if raw is None:
        return default
    return raw == "1"


async def set_bool(key: str, value: bool) -> None:
    await set_setting(key, "1" if value else "0")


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


async def clear_cache() -> list[str]:
    cur = await _db().execute("SELECT file_path FROM messages WHERE file_path IS NOT NULL")
    files = [row["file_path"] for row in await cur.fetchall()]
    await cur.close()
    async with _write_lock:
        await _db().execute("DELETE FROM messages")
        await _db().execute("DELETE FROM deleted")
        await _db().commit()
    return files


async def stats() -> dict[str, int]:
    result: dict[str, int] = {}
    for key, query in (
        ("messages", "SELECT COUNT(*) AS c FROM messages"),
        ("chats", "SELECT COUNT(*) AS c FROM chats"),
        ("deleted", "SELECT COUNT(*) AS c FROM deleted"),
    ):
        cur = await _db().execute(query)
        row = await cur.fetchone()
        await cur.close()
        result[key] = int(row["c"]) if row else 0
    return result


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

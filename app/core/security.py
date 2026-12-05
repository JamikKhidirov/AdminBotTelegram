from __future__ import annotations

import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..config import settings

log = logging.getLogger(__name__)

_cipher: Fernet | None = None


def _load_key() -> bytes:
    """Ключ шифрования сессий: SESSION_SECRET из .env или data/secret.key."""
    if settings.session_secret:
        raw = settings.session_secret.encode("utf-8")
        try:
            Fernet(raw)
        except (ValueError, TypeError) as exc:
            raise SystemExit(
                "SESSION_SECRET должен быть ключом Fernet (32 байта в base64). "
                "Сгенерировать: python -c \"from cryptography.fernet import Fernet;"
                " print(Fernet.generate_key().decode())\""
            ) from exc
        return raw

    path: Path = settings.secret_key_path
    if path.exists():
        return path.read_bytes().strip()

    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    log.warning("Создан новый ключ шифрования сессий: %s", path)
    return key


def _get_cipher() -> Fernet:
    global _cipher
    if _cipher is None:
        _cipher = Fernet(_load_key())
    return _cipher


def encrypt(value: str) -> str:
    return _get_cipher().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    try:
        return _get_cipher().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError(
            "Не удалось расшифровать сессию: ключ SESSION_SECRET не совпадает "
            "или файл data/secret.key потерян. Аккаунт нужно привязать заново."
        ) from exc

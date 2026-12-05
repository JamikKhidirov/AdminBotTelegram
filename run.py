from __future__ import annotations

import asyncio
import sys
from pathlib import Path


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def _add_local_venv() -> None:
    """Позволяет запустить `python run.py` без активации .venv.

    Библиотеки проекта лежат внутри .venv рядом с run.py, поэтому добавляем
    его site-packages в sys.path, если зависимости ещё не видны.
    """
    root = Path(__file__).resolve().parent
    venv = root / ".venv"
    if not venv.is_dir():
        return

    candidates = [venv / "Lib" / "site-packages"]  # Windows
    candidates.extend((venv / "lib").glob("python*/site-packages"))  # macOS / Linux

    for path in candidates:
        if path.is_dir() and str(path) not in sys.path:
            sys.path.insert(0, str(path))


if __name__ == "__main__":
    _utf8_console()
    _add_local_venv()

    from aiogram.exceptions import TelegramConflictError, TelegramUnauthorizedError

    from app.main import main

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except TelegramUnauthorizedError:
        print(
            "❌ Telegram не принял токен бота.\n"
            "Получите новый токен у @BotFather и обновите BOT_TOKEN в .env.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    except TelegramConflictError:
        print(
            "❌ Этот бот уже запущен в другом месте (второй компьютер/контейнер).\n"
            "Остановите второй экземпляр и запустите снова.",
            file=sys.stderr,
        )
        raise SystemExit(1)

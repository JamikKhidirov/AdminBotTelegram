from __future__ import annotations

import asyncio
import sys


def _utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


if __name__ == "__main__":
    _utf8_console()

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

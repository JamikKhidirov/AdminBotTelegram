#!/usr/bin/env bash
set -euo pipefail

# Устанавливает launchd-агент (фоновый сервис macOS) для текущего пользователя.
#   bash service/macos/install.sh

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LABEL="com.deleted-saver.bot"
SRC="$ROOT/service/macos/$LABEL.plist"
DST="$HOME/Library/LaunchAgents/$LABEL.plist"
PYTHON="$ROOT/.venv/bin/python"
RUNPY="$ROOT/run.py"

if [[ ! -x "$PYTHON" ]]; then
    echo "Не найден $PYTHON" >&2
    echo "Сначала выполните: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

mkdir -p "$ROOT/data" "$HOME/Library/LaunchAgents"

sed -e "s|__PYTHON__|$PYTHON|g" \
    -e "s|__RUN__|$RUNPY|g" \
    -e "s|__DIR__|$ROOT|g" \
    "$SRC" > "$DST"

launchctl unload "$DST" 2>/dev/null || true
launchctl load -w "$DST"

echo "Готово. Агент $LABEL загружен."
echo "Статус: launchctl list | grep $LABEL"
echo "Логи:   $ROOT/data/bot.log, launchd-out.log, launchd-err.log"
echo "Удалить: bash service/macos/uninstall.sh"

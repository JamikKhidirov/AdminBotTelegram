#!/usr/bin/env bash
set -euo pipefail

# Устанавливает systemd-службу. Запускать из корня проекта:
#   sudo bash service/linux/install.sh

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SERVICE_NAME="telegram-deleted-saver"
UNIT_SRC="$ROOT/service/linux/$SERVICE_NAME.service"
UNIT_DST="/etc/systemd/system/$SERVICE_NAME.service"
RUN_USER="${SUDO_USER:-$USER}"

if [[ $EUID -ne 0 ]]; then
    echo "Нужны права root: sudo bash service/linux/install.sh" >&2
    exit 1
fi

if [[ ! -x "$ROOT/.venv/bin/python" ]]; then
    echo "Не найден $ROOT/.venv/bin/python" >&2
    echo "Сначала выполните: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
    exit 1
fi

sed -e "s|__DIR__|$ROOT|g" -e "s|__USER__|$RUN_USER|g" "$UNIT_SRC" > "$UNIT_DST"
chmod 644 "$UNIT_DST"

systemctl daemon-reload
systemctl enable --now "$SERVICE_NAME"

echo "Готово. Служба $SERVICE_NAME запущена от пользователя $RUN_USER."
echo "Статус:  systemctl status $SERVICE_NAME"
echo "Логи:    journalctl -u $SERVICE_NAME -f   (и $ROOT/data/bot.log)"
echo "Удалить: sudo bash service/linux/uninstall.sh"

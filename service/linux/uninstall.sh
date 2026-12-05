#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="telegram-deleted-saver"

if [[ $EUID -ne 0 ]]; then
    echo "Нужны права root: sudo bash service/linux/uninstall.sh" >&2
    exit 1
fi

systemctl disable --now "$SERVICE_NAME" 2>/dev/null || true
rm -f "/etc/systemd/system/$SERVICE_NAME.service"
systemctl daemon-reload
echo "Служба $SERVICE_NAME удалена."

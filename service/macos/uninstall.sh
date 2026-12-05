#!/usr/bin/env bash
set -euo pipefail

LABEL="com.deleted-saver.bot"
DST="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl unload -w "$DST" 2>/dev/null || true
rm -f "$DST"
echo "Агент $LABEL остановлен и удалён."

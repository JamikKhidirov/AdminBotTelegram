#!/usr/bin/env bash
set -euo pipefail

# Скачивает все колёса зависимостей в wheels/ для офлайн-установки.
# Колёса платформозависимые: для Docker они не нужны.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV_PYTHON="$ROOT/.venv/bin/python"
if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "Сначала выполните scripts/bootstrap.sh" >&2
    exit 1
fi

mkdir -p wheels
"$VENV_PYTHON" -m pip download -r requirements.txt -d wheels
echo "Готово. Колёса лежат в $ROOT/wheels"

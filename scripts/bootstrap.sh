#!/usr/bin/env bash
set -euo pipefail

# Создаёт .venv внутри проекта и ставит зависимости.
# Если рядом есть папка wheels/ — установка идёт офлайн из неё.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -d .venv ]]; then
    echo "Создаю .venv..."
    python3 -m venv .venv
fi

VENV_PYTHON="$ROOT/.venv/bin/python"
"$VENV_PYTHON" -m pip install --upgrade pip

if [[ -d wheels ]]; then
    echo "Ставлю зависимости офлайн из wheels/..."
    "$VENV_PYTHON" -m pip install --no-index --find-links wheels -r requirements.txt
else
    echo "Ставлю зависимости из PyPI..."
    "$VENV_PYTHON" -m pip install -r requirements.txt
fi

"$VENV_PYTHON" -m pip check
echo
echo "Готово. Запуск: bash run.sh"

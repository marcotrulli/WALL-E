#!/usr/bin/env bash
# WALL-E Display: assistente vocale con schermo (come avvia_display.bat).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="${WALLE_PYTHON:-python3}"; [ -x ../.venv/bin/python ] && PY="$(cd .. && pwd)/.venv/bin/python"
"$PY" walle_display.py "$@"

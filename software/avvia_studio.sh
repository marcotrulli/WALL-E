#!/usr/bin/env bash
# WALL-E Audio Studio (come avvia_studio.bat).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="${WALLE_PYTHON:-python3}"; [ -x ../.venv/bin/python ] && PY="$(cd .. && pwd)/.venv/bin/python"
"$PY" walle_studio.py "$@"

#!/usr/bin/env bash
# WALL-E passo 2: video del Raspberry + analisi con il modello vision (come avvia_passo2.bat).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="${WALLE_PYTHON:-python3}"; [ -x ../.venv/bin/python ] && PY="$(cd .. && pwd)/.venv/bin/python"
"$PY" vision_llm.py "$@"

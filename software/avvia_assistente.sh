#!/usr/bin/env bash
# WALL-E passo 3: assistente vocale (come avvia_assistente.bat). Serve il server LLM (porta 5000).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="${WALLE_PYTHON:-python3}"; [ -x ../.venv/bin/python ] && PY="$(cd .. && pwd)/.venv/bin/python"
"$PY" assistente.py "$@"

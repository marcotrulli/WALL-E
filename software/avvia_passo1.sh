#!/usr/bin/env bash
# WALL-E passo 1: avvia la camera sul Raspberry e apre il viewer (come avvia_passo1.bat).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
PY="${WALLE_PYTHON:-python3}"; [ -x ../.venv/bin/python ] && PY="$(cd .. && pwd)/.venv/bin/python"
"$PY" deploy_pi.py || { echo "Errore nel collegamento al Raspberry."; exit 1; }
"$PY" viewer.py

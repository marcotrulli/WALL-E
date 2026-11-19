#!/usr/bin/env bash
# WALL-E - applicazione di controllo sul PC (come avvia_pc.bat): camera, stato, comandi, parametri, comportamenti, installazione sul Pi.
source "$(dirname "$(readlink -f "$0")")/_ambiente.sh"
echo "=== LLM: server e modello ==="
"$PY" bionic_auto.py
"$PY" walle_pc.py || read -rp "Errore (vedi sopra). Invio per chiudere... " _

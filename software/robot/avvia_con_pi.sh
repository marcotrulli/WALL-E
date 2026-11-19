#!/usr/bin/env bash
# WALL-E col RASPBERRY VERO (come avvia_con_pi.bat / avvia_simulazione.bat): il programma del robot gira sul Pi, ESP32 e scheda sono
# simulati qui e si collegano al Pi, il microfono e' quello del PC. Opzione: ./avvia_con_pi.sh --tastiera
source "$(dirname "$(readlink -f "$0")")/_ambiente.sh"
echo "=== LLM: server e modello ==="
"$PY" bionic_auto.py
echo "=== Installo e avvio il programma sul Raspberry ($PI) ==="
"$PY" aspetta_pi.py --ip "$PI"
if ! "$PY" deploy_robot.py; then
    echo "Errore nel collegamento al Raspberry."; read -rp "Invio per uscire... " _; exit 1
fi
apri "WALL-E ESP32 simulato" "$PY" sim/esp32_sim.py --collega "$PI"
apri "WALL-E scheda stampante simulata" "$PY" sim/scheda_sim.py --collega "$PI"
sleep 3
"$PY" assistente_robot.py --pi "ws://$PI:8765/" "$@"

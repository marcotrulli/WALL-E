#!/usr/bin/env bash
# WALL-E - simulazione completa SUL PC, senza Raspberry (come avvia_simulazione_locale.bat): ESP32 e scheda finti + programma del
# Raspberry + prova con l'LLM. Nelle finestre dei simulatori puoi scrivere: forza smart_servo_5, caldo ..., muto ..., stato.
source "$(dirname "$(readlink -f "$0")")/_ambiente.sh"
export WALLE_RUOLO=pc                     # anche su un Linux qualsiasi il "Pi" qui e' simulato
apri "WALL-E ESP32 simulato" "$PY" sim/esp32_sim.py
apri "WALL-E scheda stampante simulata" "$PY" sim/scheda_sim.py
sleep 1
apri "WALL-E Raspberry (programma principale)" "$PY" -m pi.main
sleep 5
"$PY" prova_robot.py --reagisci "$@"

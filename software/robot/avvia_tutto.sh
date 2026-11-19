#!/usr/bin/env bash
# WALL-E - AVVIA TUTTO (Linux), stessi passi di avvia_tutto.bat:
#   1. chiude le copie vecchie   2. LLM: server + Gemma 4 12B (BIONIC / LM Studio)   3. Raspberry: installa e avvia il programma
#   4. simulatori ESP32 e scheda (si collegano al Pi)   5. assistente vocale + app di controllo
# Opzione: ./avvia_tutto.sh --tastiera   (scrivi le frasi invece di parlare)
source "$(dirname "$(readlink -f "$0")")/_ambiente.sh"

echo; echo "=== 1/5  Chiudo i programmi vecchi ==="
bash ./chiudi_vecchi.sh

echo; echo "=== 2/5  LLM: server e modello ==="
"$PY" bionic_auto.py || echo "(LLM non pronto: il robot parte lo stesso, ma senza cervello finche' non accendi il server sulla porta 5000)"

echo; echo "=== 3/5  Raspberry ($PI): installo e avvio il programma ==="
"$PY" aspetta_pi.py --ip "$PI"
if ! "$PY" deploy_robot.py; then
    echo; echo "ERRORE: il Raspberry non risponde. Controlla che sia acceso e sulla stessa rete ($PI)."
    read -rp "Invio per uscire... " _; exit 1
fi

echo; echo "=== 4/5  Simulatori ESP32 e scheda ==="
apri "WALL-E ESP32 simulato" "$PY" sim/esp32_sim.py --collega "$PI"
apri "WALL-E scheda simulata" "$PY" sim/scheda_sim.py --collega "$PI"
sleep 4

echo; echo "=== 5/5  Assistente vocale e app di controllo ==="
apri "WALL-E assistente vocale" "$PY" assistente_robot.py --pi "ws://$PI:8765/" "$@"
sleep 2
apri "WALL-E app di controllo" "$PY" walle_pc.py

echo; echo "Fatto. Il robot si sta svegliando: ci vogliono circa 40 secondi per Whisper e la visione."
echo "Per spegnere tutto: ./chiudi_vecchi.sh  (e  python3 deploy_robot.py --stop  per il Pi)"

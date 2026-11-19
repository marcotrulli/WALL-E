#!/usr/bin/env bash
# Chiude le copie di WALL-E rimaste aperte (assistente, simulatori, app, prove) prima di riavviare tutto. Come chiudi_vecchi.ps1 su Windows.
NOMI='assistente_robot|assistente\.py|walle_display|esp32_sim|scheda_sim|walle_pc|monitor_pc|isola_clic|registra_clic|prova_robot|potenza_pi'
n=0
for pid in $(pgrep -f "python[0-9.]* .*($NOMI)" 2>/dev/null); do
    [ "$pid" = "$$" ] && continue
    kill "$pid" 2>/dev/null && n=$((n + 1))
done
if [ "$n" -gt 0 ]; then echo "chiusi $n programmi vecchi"; sleep 2; fi
exit 0

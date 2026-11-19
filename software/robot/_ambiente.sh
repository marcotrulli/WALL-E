#!/usr/bin/env bash
# Pezzi comuni ai lanciatori Linux (si include con "source"): cartella, python, indirizzo del Pi, apertura delle finestre.
# Variabili utili:  WALLE_PYTHON (python da usare)   WALLE_PI_IP (indirizzo del Raspberry)   WALLE_TERMINALE=no (tutto in background con log)
set -u
ROBOT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
cd "$ROBOT_DIR" || exit 1
mkdir -p log

# python: quello scelto a mano, poi l'ambiente creato da installa_linux.sh (../../.venv), poi python3 di sistema
if [ -n "${WALLE_PYTHON:-}" ]; then PY="$WALLE_PYTHON"
elif [ -x "$ROBOT_DIR/../../.venv/bin/python" ]; then PY="$(cd "$ROBOT_DIR/../.." && pwd)/.venv/bin/python"   # senza ".." nel percorso: Python 3.14 sbaglia sys.prefix
else PY="python3"; fi
export PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8

# indirizzo del Pi: config/pi_accesso.json o WALLE_PI_IP (stessa regola di common.py)
PI="$("$PY" -c 'import common; print(common.PI_IP)' 2>/dev/null || echo 192.168.1.188)"

# apri "Titolo" comando argomenti...   -> come "start ... cmd /k" di Windows: una finestra di terminale che resta aperta.
# Senza desktop (o con WALLE_TERMINALE=no) parte in background e scrive in log/<titolo>.log
apri() {
    local titolo="$1"; shift
    local cmd; cmd="$(printf '%q ' "$@")"
    local tenere="cd $(printf '%q' "$ROBOT_DIR"); $cmd; echo; read -rp 'Finito. Invio per chiudere la finestra... ' _"
    if [ "${WALLE_TERMINALE:-si}" != "no" ] && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
        if command -v gnome-terminal >/dev/null 2>&1; then gnome-terminal --title="$titolo" -- bash -c "$tenere" >/dev/null 2>&1 & return
        elif command -v ptyxis >/dev/null 2>&1; then ptyxis --new-window -- bash -c "$tenere" >/dev/null 2>&1 & return
        elif command -v konsole >/dev/null 2>&1; then konsole -p tabtitle="$titolo" -e bash -c "$tenere" >/dev/null 2>&1 & return
        elif command -v xfce4-terminal >/dev/null 2>&1; then xfce4-terminal -T "$titolo" -x bash -c "$tenere" >/dev/null 2>&1 & return
        elif command -v xterm >/dev/null 2>&1; then xterm -T "$titolo" -e bash -c "$tenere" >/dev/null 2>&1 & return
        fi
    fi
    local file; file="log/$(printf '%s' "$titolo" | tr -c 'A-Za-z0-9_-' '_').log"
    nohup "$@" > "$file" 2>&1 < /dev/null &
    echo "   $titolo: in background (pid $!), log in $ROBOT_DIR/$file"
}

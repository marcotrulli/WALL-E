#!/usr/bin/env bash
# WALL-E - installazione su Linux. Da lanciare una volta dalla cartella WALL-E estratta:   bash installa_linux.sh
#   - su un PC (Fedora, Ubuntu/Debian/Mint, Arch, openSUSE...): pacchetti di sistema + ambiente Python in .venv + PyTorch (CUDA se c'e' NVIDIA)
#   - su un Raspberry Pi: installa solo la parte del robot (raspberry/installa_raspberry.sh)
# Opzioni:  --solo-pi (forza la parte Raspberry)   --solo-pc   --senza-sistema (non usa sudo: i pacchetti di sistema li metti tu)
set -euo pipefail
QUI="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$QUI"

RUOLO=""; SISTEMA=si
for a in "$@"; do
    case "$a" in
        --solo-pi) RUOLO=pi ;; --solo-pc) RUOLO=pc ;; --senza-sistema) SISTEMA=no ;;
        *) echo "opzione sconosciuta: $a"; exit 2 ;;
    esac
done
if [ -z "$RUOLO" ]; then
    if tr -d '\0' < /proc/device-tree/model 2>/dev/null | grep -qi raspberry; then RUOLO=pi; else RUOLO=pc; fi
fi

if [ "$RUOLO" = pi ]; then
    echo "=== Raspberry Pi: installo la parte del robot ==="
    exec bash "$QUI/raspberry/installa_raspberry.sh"
fi

SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
echo "=== 1/5  Pacchetti di sistema ==="
if [ "$SISTEMA" = si ]; then
    if command -v dnf >/dev/null 2>&1; then            # Fedora, Nobara, RHEL...
        $SUDO dnf install -y python3 python3-pip python3-tkinter portaudio espeak-ng openssh-clients git || true
    elif command -v apt-get >/dev/null 2>&1; then      # Debian, Ubuntu, Mint, Pop!_OS...
        $SUDO apt-get update
        $SUDO apt-get install -y python3 python3-venv python3-pip python3-tk libportaudio2 espeak-ng openssh-client git || true
    elif command -v pacman >/dev/null 2>&1; then       # Arch, Manjaro, EndeavourOS
        $SUDO pacman -S --needed --noconfirm python python-pip tk portaudio espeak-ng openssh git || true
    elif command -v zypper >/dev/null 2>&1; then       # openSUSE
        $SUDO zypper --non-interactive install python3 python3-pip python3-tk portaudio espeak-ng openssh git || true
    else
        echo "Gestore di pacchetti non riconosciuto: installa a mano Python 3 con tkinter, PortAudio ed espeak-ng."
    fi
else
    echo "(saltati: --senza-sistema)"
fi

echo; echo "=== 2/5  Python ==="
# torch, ctranslate2 (Whisper) e ultralytics escono con le ruote per le versioni nuove di Python con qualche mese di ritardo:
# si preferisce una versione 3.11-3.13 se c'e'; su Fedora con Python di sistema troppo nuovo si prova a installare la 3.13 accanto.
scegli_python() {
    for p in python3.13 python3.12 python3.11; do command -v "$p" >/dev/null 2>&1 && { echo "$p"; return; }; done
    echo python3
}
PYS="$(scegli_python)"
VER="$("$PYS" -c 'import sys; print("%d%02d" % sys.version_info[:2])')"
if [ "$VER" -ge 314 ] && [ "$SISTEMA" = si ] && command -v dnf >/dev/null 2>&1; then
    echo "Python di sistema $("$PYS" --version): provo ad aggiungere Python 3.13 (piu' compatibile con PyTorch e Whisper)"
    $SUDO dnf install -y python3.13 python3.13-tkinter 2>/dev/null || $SUDO dnf install -y python3.13 || true
    PYS="$(scegli_python)"
fi
"$PYS" --version
"$PYS" -c 'import tkinter' 2>/dev/null || echo "ATTENZIONE: manca tkinter per $PYS (pacchetto python3-tkinter / python3-tk): le finestre non partiranno"

echo; echo "=== 3/5  Ambiente Python in .venv ==="
[ -x .venv/bin/python ] || "$PYS" -m venv .venv || true
PY="$QUI/.venv/bin/python"
if ! "$PY" -m pip --version >/dev/null 2>&1; then
    "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
fi
if ! "$PY" -m pip --version >/dev/null 2>&1; then
    rm -rf .venv
    echo "ERRORE: non riesco a creare l'ambiente Python con pip. Installa il pacchetto 'venv' del tuo Python"
    echo "  (Ubuntu/Debian: sudo apt install python3-venv   Fedora: sudo dnf install python3-pip) e rilancia."
    exit 1
fi
"$PY" -m pip install --upgrade pip

echo; echo "=== 4/5  PyTorch e pacchetti del programma ==="
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    "$PY" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
else
    echo "(nessuna GPU NVIDIA trovata: PyTorch per CPU, la visione sara' lenta)"
    "$PY" -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
fi
"$PY" -m pip install -r requirements-pc.txt

echo; echo "=== 5/5  Configurazione di questo PC ==="
CFG="software/robot/config"
if [ ! -f "$CFG/pi_accesso.json" ]; then
    cp "$CFG/pi_accesso.esempio.json" "$CFG/pi_accesso.json"
    echo "Creato $CFG/pi_accesso.json: mettici indirizzo e utente del TUO Raspberry (password vuota = chiavi SSH, consigliato:"
    echo "   ssh-keygen -t ed25519   e poi   ssh-copy-id pi@INDIRIZZO_DEL_PI )"
fi
chmod +x software/*.sh software/robot/*.sh raspberry/*.sh 2>/dev/null || true
mkdir -p "${WALLE_DATI_BASE:-$HOME/WALL-E-dati}"
# microfono: l'utente deve poter usare l'audio (di solito gia' vero); seriale USB (scheda vera): gruppo dialout
if getent group dialout >/dev/null && ! id -nG | grep -qw dialout; then
    echo "Per usare ESP32/scheda via USB da questo PC:   sudo usermod -aG dialout $USER   (poi esci e rientra)"
fi

echo
echo "Fatto. Prossimi passi:"
echo "  1. modelli (circa 2 GB):   .venv/bin/python software/robot/scarica_modelli.py"
echo "  2. server LLM compatibile OpenAI sulla porta 5000 (LM Studio: 'lms server start -p 5000', con Gemma 4 12B caricato)"
echo "  3. avvio:   software/robot/avvia_tutto.sh   (col Raspberry)   oppure   software/robot/avvia_simulazione_locale.sh   (senza)"

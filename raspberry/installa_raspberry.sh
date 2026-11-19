#!/usr/bin/env bash
# WALL-E - installa la parte del ROBOT direttamente su un Raspberry Pi (Raspberry Pi OS / Debian, testato su Raspbian 13 "trixie", Pi 3A+).
# Fa le stesse copie di deploy_robot.py (che di solito le fa il PC via SSH), ma dal Pi stesso:
#   ~/walle/robot  = pi/, config/, assets/, moduli comuni     ~/walle/audio = i suoni (se ci sono nella cartella "Audio MP3")
# Uso (sul Pi, dalla cartella WALL-E estratta):   bash raspberry/installa_raspberry.sh  [--avvio-automatico] [--senza-apt]
set -euo pipefail
QUI="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APT=si; AUTO=no
for a in "$@"; do
    case "$a" in --senza-apt) APT=no ;; --avvio-automatico) AUTO=si ;; *) echo "opzione sconosciuta: $a"; exit 2 ;; esac
done

# la cartella robot: nel pacchetto e' ../software/robot, nella cartella di lavoro ../robot
for c in "$QUI/../software/robot" "$QUI/../robot"; do [ -f "$c/pi/main.py" ] && { SRC="$(cd "$c" && pwd)"; break; }; done
[ -n "${SRC:-}" ] || { echo "Non trovo la cartella robot (software/robot/pi/main.py)"; exit 1; }
for c in "$SRC/../../Audio MP3" "$SRC/../../audio"; do [ -d "$c" ] && { AUDIO="$(cd "$c" && pwd)"; break; }; done

if [ "$APT" = si ]; then
    echo "=== Pacchetti (apt) ==="
    sudo apt-get update
    # tutto dai pacchetti del sistema: sul Pi 3A+ (512 MB) pip compilerebbe per ore
    sudo apt-get install -y python3 python3-numpy python3-pil python3-av python3-serial python3-tk \
        python3-lgpio python3-spidev python3-rpi-lgpio python3-picamera2 rpicam-apps ffmpeg alsa-utils || true
fi

DST="$HOME/walle/robot"
echo "=== Copio il programma in $DST ==="
mkdir -p "$DST"/{pi,config,assets,log,firmware/strumenti}
cp "$SRC"/{common.py,walle_proto.py,ws.py,link.py,occhi.py} "$DST/"
cp "$SRC"/pi/*.py "$DST/pi/"
cp "$SRC/config/robot.json" "$DST/config/"
[ -f "$SRC/config/occhi.json" ] && cp "$SRC/config/occhi.json" "$DST/config/"
[ -f "$SRC/assets/logo.png" ] && cp "$SRC/assets/logo.png" "$DST/assets/"
[ -f "$SRC/firmware/strumenti/prova_scheda.py" ] && cp "$SRC/firmware/strumenti/prova_scheda.py" "$DST/firmware/strumenti/"
# locale.json: impostazioni di QUESTO Pi. Non si sovrascrive. {} = dispositivi come in robot.json (seriali vere: WALLE_VERO=1)
[ -f "$DST/config/locale.json" ] || echo '{}' > "$DST/config/locale.json"
echo "copiati $(find "$DST" -name '*.py' | wc -l) file python"

if [ -n "${AUDIO:-}" ]; then
    echo "=== Suoni: $AUDIO -> ~/walle/audio ==="
    mkdir -p "$HOME/walle/audio"
    cp -r "$AUDIO"/. "$HOME/walle/audio/"
else
    echo "(nessuna cartella 'Audio MP3' accanto a software/: i suoni li copi tu in ~/walle/audio, con walle_studio.json)"
fi

if [ "$AUTO" = si ]; then
    echo "=== Avvio automatico all'accensione (sessione grafica) ==="
    mkdir -p "$HOME/.config/autostart"
    cat > "$HOME/.config/autostart/walle-robot.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=WALL-E robot
Exec=bash -c 'cd $DST && PYTHONUNBUFFERED=1 python3 -m pi.main > log/main.log 2>&1'
X-GNOME-Autostart-enabled=true
EOF
    echo "creato ~/.config/autostart/walle-robot.desktop (per toglierlo: cancellalo)"
fi

echo
echo "Fatto. Avvio a mano:   cd ~/walle/robot && python3 -m pi.main            (con finestre di gestione e display)"
echo "                        cd ~/walle/robot && python3 -m pi.main --senza-gui"
echo "Dal PC di solito non serve: avvia_tutto (.bat/.sh) copia e avvia tutto via SSH."

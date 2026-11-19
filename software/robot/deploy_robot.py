#!/usr/bin/env python3
"""Installa e avvia il programma del robot sul Raspberry (via SSH, come deploy_pi.py della camera).

Copia in ~/walle/robot SOLO la parte del Pi (pi/, config/, assets/ e i moduli comuni), scrive
config/locale.json con l'indirizzo di questo PC (dove girano ESP32 e scheda simulati) e avvia
"python3 -m pi.main" con le due finestre (gestione + display del busto) sullo schermo del Pi.

Uso (dalla cartella robot):
    python deploy_robot.py               # copia, (ri)avvia, mostra il log e la RAM usata
    python deploy_robot.py --stop        # ferma il programma sul Pi (i motori si fermano)
    python deploy_robot.py --log         # ultime righe del log del Pi
    python deploy_robot.py --senza-gui   # senza finestre
    python deploy_robot.py --display-intero
    python deploy_robot.py --vero        # dispositivi VERI sulle seriali del Pi (quando ci saranno)
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import paramiko
except ImportError:
    sys.exit("Manca paramiko: pip install paramiko")
from common import accesso_pi  # noqa: E402   indirizzo/utente/password: config/pi_accesso.json o WALLE_PI_IP/USER/PASS

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

FILES = ["common.py", "walle_proto.py", "ws.py", "link.py", "occhi.py", "config/robot.json", "assets/logo.png"]
REMOTE = "walle/robot"
PATTERN = "python3 -m pi[.]"                # solo i nostri processi


def run(ssh, cmd, show=True):
    _, out, err = ssh.exec_command(cmd, timeout=60)
    o = out.read().decode("utf-8", "replace") + err.read().decode("utf-8", "replace")
    if show and o.strip():
        print(o.rstrip())
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--log", action="store_true")
    ap.add_argument("--ram", action="store_true", help="RAM e CPU usate sul Pi")
    ap.add_argument("--vero", action="store_true")
    ap.add_argument("--senza-gui", action="store_true")
    ap.add_argument("--display-intero", action="store_true")
    args = ap.parse_args()

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    acc = accesso_pi()
    print(f"Connessione a {acc['utente']}@{acc['ip']} ...")
    # password vuota -> chiavi SSH / agente (consigliato su Linux)
    ssh.connect(acc["ip"], username=acc["utente"], password=acc["password"] or None, timeout=10)

    if args.log:
        run(ssh, f"sed 's/\\x1b\\[[0-9;]*m//g' ~/{REMOTE}/log/main.log | tail -60")
        return
    if args.ram:
        show_ram(ssh)
        return
    # fermo il programma (e il vecchio server camera di ieri, che terrebbe occupata la camera)
    # [.] e [-] nei modelli: il comando ricevuto dal Pi contiene le parole scritte per intero e pkill -f ucciderebbe la propria shell
    # PRIMA di arrivare ai comandi dopo (la camera restava accesa e occupata)
    run(ssh, f"pkill -INT -f '{PATTERN}main'; sleep 1.5; pkill -f '{PATTERN}'; pkill -f 'pi_camera_server[.]py'; "
             "pkill -f 'rpicam[-]vid'; true", show=False)
    if args.stop:
        print("Programma del robot fermato.")
        return

    sftp = ssh.open_sftp()
    home = sftp.normalize(".")

    def mkdirs(path):
        cur = home
        for part in path.split("/"):
            cur += "/" + part
            try:
                sftp.stat(cur)
            except IOError:
                sftp.mkdir(cur)

    files = FILES + ["pi/" + f for f in sorted(os.listdir(os.path.join(HERE, "pi"))) if f.endswith(".py")]
    if os.path.exists(os.path.join(HERE, "config", "occhi.json")):          # espressioni degli occhi disegnate nell'editor
        files.append("config/occhi.json")
    for d in ("", "/pi", "/config", "/assets", "/log"):
        mkdirs(REMOTE + d)
    for f in files:
        sftp.put(os.path.join(HERE, f.replace("/", os.sep)), f"{home}/{REMOTE}/{f}")
    print(f"copiati {len(files)} file in ~/{REMOTE}")

    local = {}
    try:                         # la chiave personale del collegamento (config/locale.json del PC, sezione "pc") deve valere anche sul Pi
        with open(os.path.join(HERE, "config", "locale.json"), encoding="utf-8") as fh:
            pc_locale = json.load(fh).get("pc")
        if isinstance(pc_locale, dict):
            local["pc"] = pc_locale
    except (OSError, ValueError):
        pass
    if not args.vero:
        # il Pi ASCOLTA e i simulatori sul PC si collegano a lui (cosi' il firewall di Windows non blocca nulla)
        local["dispositivi"] = {"esp32": {"url": "tcplisten://0.0.0.0:7001"}, "scheda": {"url": "tcplisten://0.0.0.0:7002"}}
        print(f"dispositivi simulati: avvia sul PC  sim\\esp32_sim.py --collega {acc['ip']}  e  sim\\scheda_sim.py --collega {acc['ip']}")
    with sftp.open(f"{home}/{REMOTE}/config/locale.json", "w") as fh:
        fh.write(json.dumps(local, indent=1))
    sftp.close()

    flags = " ".join(f for f, on in (("--senza-gui", args.senza_gui), ("--display-intero", args.display_intero)) if on)
    env = "WALLE_VERO=1 " if args.vero else ""
    env += "DISPLAY=:0 WAYLAND_DISPLAY=wayland-0 XDG_RUNTIME_DIR=/run/user/$(id -u) PYTHONUNBUFFERED=1"
    # "cd ...;" e non "cd ... &&": altrimenti finisce in background tutta la lista, che tiene aperto il canale SSH
    run(ssh, f"cd ~/{REMOTE}; {env} setsid nohup python3 -m pi.main {flags} < /dev/null > log/main.log 2>&1 &", show=False)
    print("avviato, aspetto 12 s ...")
    time.sleep(12)
    print("----- log del Pi")
    run(ssh, f"sed 's/\\x1b\\[[0-9;]*m//g' ~/{REMOTE}/log/main.log | tail -40")
    show_ram(ssh)
    if not run(ssh, f"pgrep -f '{PATTERN}main' | head -1", show=False).strip():
        # senza questo il deploy diceva "avviato" anche se il programma non era partito (porte occupate, errore di import)
        print("\nERRORE: il programma del robot sul Pi NON e' in esecuzione (vedi il log qui sopra).")
        sys.exit(1)


def show_ram(ssh):
    print("----- RAM")
    run(ssh, "ps -eo rss,args | grep -E '[p]ython3 -m pi|[r]picam-vid' | awk '{printf \"%6.1f MB  %s %s %s\\n\", $1/1024, $2, $3, $4; "
             "s+=$1} END {printf \"%6.1f MB  totale\\n\", s/1024}'; free -m | head -2; "
             "echo; echo CPU:; top -bn1 | head -15 | tail -9")


if __name__ == "__main__":
    main()

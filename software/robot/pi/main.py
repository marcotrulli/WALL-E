#!/usr/bin/env python3
"""WALL-E - PROGRAMMA PRINCIPALE del Raspberry.

Fa da centralino del bus locale e avvia i sottoprogrammi come PROCESSI SEPARATI, tutti allo stesso livello:
    rx (+ collegamento col PC)   state_manager   intera   loco   debug
e le due finestre (se c'e' uno schermo):  gui (gestione)   display (schermo del busto)
Se un sottoprogramma si blocca o muore: i motori si fermano SUBITO (loco.stop) e lo riavvia.
Una finestra chiusa a mano resta chiusa; una finestra caduta viene riaperta.

Uso (dalla cartella robot):
    python -m pi.main                 # coi dispositivi SIMULATI (sim/esp32_sim.py e sim/scheda_sim.py)
    python -m pi.main --senza-gui     # senza finestre
    python -m pi.main --display-intero   # display del busto a schermo intero
    WALLE_VERO=1 python -m pi.main    # sul robot vero: porte seriali "url_vero" di config/robot.json
"""
import os
import signal
import subprocess
import sys
import threading
import time

from common import ON_PI, ROOT, camere, load_config, make_log
from pi.bus import Broker, BusClient

log = make_log("main", "\033[1m")


def main():
    cfg = load_config()
    port = cfg["bus"]["porta"]
    threading.Thread(target=Broker(port, log).serve_forever, daemon=True).start()
    time.sleep(0.2)
    cams = camere(cfg)                                          # {nome: impostazioni}: "testa", e "busto" quando ci sara' (config "camere")
    puo = lambda c: ON_PI or c.get("sorgente") == "finta"      # noqa: E731  (sul PC le camere vere non ci sono; quelle "finte" si')
    want = {n: bool(c.get("attiva")) and puo(c) for n, c in cams.items()}
    annuncia = set()

    def on_bus(topic, d, da):
        if topic == "pc.cmd" and d.get("cmd") == "camera":      # il PC accende/spegne una camera (campo "nome"; senza nome = la prima; "tutte" = tutte)
            nome = d.get("nome")
            for n in (list(cams) if nome == "tutte" else [nome if nome in cams else next(iter(cams))]):
                want[n] = bool(d.get("attiva")) and puo(cams[n])
        elif topic == "pc.collegato":
            annuncia.update(cams)                                # al PC appena collegato dico quali camere sono accese
    bus = BusClient("main", ["pc.cmd", "pc.collegato"], port, on_bus, log=log)

    names = ["debug", "rx", "state_manager", "intera", "loco", "potenza"]
    if cfg["pc"].get("ospite", "rx") == "pc_link":
        names.insert(2, "pc_link")
    # le due finestre: gestione e display del busto (solo se c'e' uno schermo)
    has_screen = os.name == "nt" or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    gui_names = [] if "--senza-gui" in sys.argv or not has_screen else ["gui", "display"]
    if not has_screen:
        log("nessuno schermo: parto senza finestre")
    names += gui_names
    cam_proc = {n: f"camera:{n}" for n in cams}                  # nome del processo di ogni camera
    optional = set(gui_names) | {"potenza"} | set(cam_proc.values())   # se cadono non serve fermare i motori
    procs, restarts = {}, {n: 0 for n in names + list(cam_proc.values())}
    da_riavviare = {}                                       # nome -> istante in cui riavviarlo (senza fermare il ciclo di controllo)

    def start(n):
        args = [sys.executable, "-m", "pi." + n.split(":")[0]] + ([n.split(":", 1)[1]] if n.startswith("camera:") else [])
        if n == "display" and "--display-intero" in sys.argv:
            args.append("--schermo-intero")
        procs[n] = subprocess.Popen(args, cwd=ROOT)
        log(f"avviato {n} (pid {procs[n].pid})")

    for n in names:
        start(n)
        time.sleep(0.3)

    def shutdown(*_):
        log("spegnimento: fermo i motori e chiudo i sottoprogrammi")
        bus.pub("loco.stop", {"motivo": "spegnimento"})
        time.sleep(0.5)
        for p in procs.values():
            p.terminate()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    cam_state = {n: None for n in cams}
    while True:
        time.sleep(0.5)
        for n, c in cams.items():
            pn = cam_proc[n]
            if want[n] and pn not in procs and pn not in da_riavviare:
                start(pn)
            elif not want[n] and pn in procs:
                procs.pop(pn).terminate()
                log(f"camera {n} spenta")
            if cam_state[n] != want[n] or n in annuncia:
                cam_state[n] = want[n]
                annuncia.discard(n)
                bus.pub("pc.out", {"t": "evt", "evt": "CAMERA", "nome": n, "attiva": want[n], "porta": c["porta"], "sorgente": c["sorgente"]})
        for n, quando in list(da_riavviare.items()):
            if time.monotonic() >= quando:
                da_riavviare.pop(n)
                if n not in procs:
                    start(n)
        for n, p in list(procs.items()):
            if p.poll() is not None:
                if n in optional:
                    if p.returncode == 0:             # finestra chiusa a mano: la lascio chiusa
                        log(f"finestra {n} chiusa")
                        procs.pop(n)
                        continue
                    log(f"!! finestra {n} caduta (codice {p.returncode}) -> la riapro")
                else:
                    log(f"!! {n} si e' fermato (codice {p.returncode}) -> motori fermi e riavvio")
                    bus.pub("loco.stop", {"motivo": f"{n} caduto"})
                restarts[n] = restarts.get(n, 0) + 1
                procs.pop(n, None)
                da_riavviare[n] = time.monotonic() + min(10, restarts[n])     # attesa crescente, ma il resto continua a essere controllato


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    main()

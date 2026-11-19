#!/usr/bin/env python3
"""PROVA: tu scrivi -> LLM (schema strict) -> comando JSON al Raspberry -> Loco/Intera -> ESP32/scheda (simulati)
e indietro: telemetria ed eventi -> LLM.

Uso (dalla cartella robot, con simulatori e "python -m pi.main" gia' avviati, oppure avvia_simulazione.bat):
    python prova_robot.py                     # con l'LLM di BIONIC (porta 5000)
    python prova_robot.py --senza-llm         # comandi a mano, per provare la catena senza LLM
    python prova_robot.py --reagisci          # l'LLM reagisce da solo agli eventi del robot (mano stretta...)

Comandi speciali:  /c <comportamento> [occhi_sx] [occhi_dx] [emozione] [stato]   /stop   /salute   /tel   /cat   /esci
"""
import argparse
import json
import os
import queue
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import load_config, make_log  # noqa: E402
from pc.cervello import Cervello, pick_model  # noqa: E402
from pc.robot_client import RobotClient  # noqa: E402

log = make_log("pc", "\033[96m")
REACT = {"FORZA", "TEMP_ALTA", "NON_RISPONDE", "COMPORTAMENTO_FALLITO", "DISPOSITIVO_MUTO", "WATCHDOG"}
DESCR = {
    "FORZA": "qualcuno ti stringe/spinge: {parte} (forza {val} kg*cm)",
    "TEMP_ALTA": "il motore {parte} e' troppo caldo ({val} C) e si e' spento per sicurezza",
    "NON_RISPONDE": "il motore {parte} non risponde piu'",
    "COMPORTAMENTO_FALLITO": "il movimento '{comportamento}' non e' riuscito: {motivo}",
    "DISPOSITIVO_MUTO": "la scheda {dev} non risponde",
    "WATCHDOG": "la scheda {dev} si e' fermata per sicurezza",
}


def main():
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--pi", default=f"ws://127.0.0.1:{cfg['pc']['porta']}/", help="indirizzo del Raspberry (sul robot: ws://wall-e.local:8765/)")
    ap.add_argument("--chiave", default=cfg["pc"]["chiave"])
    ap.add_argument("--api", default="http://127.0.0.1:5000/v1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--senza-llm", action="store_true")
    ap.add_argument("--reagisci", action="store_true", help="l'LLM reagisce da solo agli eventi del robot")
    ap.add_argument("--muto", action="store_true", help="niente campo 'parla' (come sara' sul robot vero)")
    args = ap.parse_args()

    reactions = queue.Queue()

    def on_event(e):
        if e["evt"] == "STATO":
            log(f"   <- stato: {e.get('stato')} ({e.get('motivo')})")
            return
        extra = {k: v for k, v in e.items() if k not in ("v", "t", "ts", "id", "evt", "_ricevuto")}
        log(f"   <- EVENTO {e['evt']} {json.dumps(extra, ensure_ascii=False)}")
        if args.reagisci and e["evt"] in REACT:
            try:
                reactions.put(DESCR[e["evt"]].format(**{k: e.get(k, "?") for k in ("parte", "val", "comportamento", "motivo", "dev")}))
            except (KeyError, IndexError):
                pass

    robot = RobotClient(args.pi, args.chiave, on_event=on_event, log=log)
    for i in range(20):
        try:
            cat = robot.connect()
            break
        except OSError as ex:
            if i == 0:
                log(f"aspetto il Raspberry su {args.pi} ... ({ex})")
            time.sleep(1)
    else:
        sys.exit("Raspberry non raggiungibile: hai avviato  python -m pi.main  (o avvia_simulazione.bat)?")
    robot.keep_connected()
    log(f"collegato. Catalogo: {len(cat['stati'])} stati, {len(cat['comportamenti'])} comportamenti, "
        f"{len(cat['occhi'])} animazioni occhi, {len(cat['emozioni'])} emozioni, {len(cat['suoni'])} suoni")

    brain = None
    if not args.senza_llm:
        try:
            model = pick_model(args.api, args.model)
            brain = Cervello(args.api, model, cat, parla=not args.muto)
            log(f"LLM: {model}")
        except Exception as ex:
            log(f"LLM non disponibile ({ex}): passo ai comandi a mano (/c ...)")
    llm_lock = threading.Lock()

    def think_and_act(text):
        with llm_lock:
            ctx = robot.context_text()
            log(f"   [robot] {ctx}")
            try:
                plan = brain.decide(text, ctx)
            except Exception as ex:
                log("errore LLM:", ex)
                return
            shown = {k: v for k, v in plan.items() if not k.startswith("_")}
            log(f"   LLM ({plan['_secondi']} s): {json.dumps(shown, ensure_ascii=False)}"
                + (f"   corretti: {plan['_corretto']}" if plan["_corretto"] else ""))
            if plan["parla"]:
                log(f"   WALL-E dice: {plan['parla']}  (solo test: sul robot vero niente voce)")
            if plan["ferma"]:
                ok, err = robot.stop()
                log(f"   -> stop  {'OK' if ok else 'RIFIUTATO: ' + err}")
            fields = brain.to_command(plan)
            ok, err = robot.esprimi(**fields)
            log(f"   -> esprimi {json.dumps({k: v for k, v in fields.items() if v}, ensure_ascii=False)}  "
                f"{'OK' if ok else 'RIFIUTATO: ' + err}")

    def reaction_worker():
        while True:
            txt = reactions.get()
            if brain:
                log(f"   (reagisco all'evento: {txt})")
                think_and_act("[evento dal robot] " + txt)

    threading.Thread(target=reaction_worker, daemon=True).start()

    print("\nScrivi una frase per WALL-E (oppure /c saluto felici felici Felice, /stop, /salute, /tel, /cat, /esci)")
    while True:
        try:
            text = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text in ("/esci", "/exit"):
            break
        if text == "/stop":
            print(robot.stop())
        elif text == "/salute":
            print(robot.salute())
            time.sleep(0.5)
        elif text == "/tel":
            print(json.dumps(robot.tel, ensure_ascii=False, indent=1))
        elif text == "/cat":
            print(json.dumps({k: v for k, v in cat.items() if k != "suoni"}, ensure_ascii=False, indent=1))
        elif text.startswith("/c "):
            w = text.split()[1:]
            fields = {"comportamento": w[0]}
            if len(w) > 1:
                fields["occhi_sx"] = w[1]
            if len(w) > 2:
                fields["occhi_dx"] = w[2]
            if len(w) > 3:
                clips = cat["emozioni"].get(w[3], [])
                fields["suono"] = clips[0] if clips else w[3]
            if len(w) > 4:
                fields["stato"] = w[4]
            ok, err = robot.esprimi(**fields)
            log(f"   -> esprimi {fields}  {'OK' if ok else 'RIFIUTATO: ' + err}")
        elif text.startswith("/sim "):              # /sim esp32 forza smart_servo_5  -> guasti nei simulatori
            import socket
            from urllib.parse import urlparse
            w = text.split(None, 2)
            try:
                port = urlparse(cfg["dispositivi"][w[1]]["url"]).port + 100
                with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
                    s.sendall((w[2] + "\n").encode())
                log(f"   simulatore {w[1]}: {w[2]}")
            except (KeyError, IndexError, OSError) as ex:
                log("   /sim <esp32|scheda> <comando>:", ex)
        elif text.startswith("/attendi"):
            time.sleep(float(text.split()[1]) if len(text.split()) > 1 else 1)
        elif brain:
            think_and_act(text)
        else:
            log("senza LLM: usa /c <comportamento> ...")
    robot.close()


if __name__ == "__main__":
    main()

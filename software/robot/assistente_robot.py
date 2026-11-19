#!/usr/bin/env python3
"""WALL-E - assistente vocale del PC collegato al ROBOT (Raspberry).

  microfono Kinect (PC) -> "Wall-E" -> Whisper (PC) -> cervello LLM con schema strict (PC)
      -> comando "esprimi" al Raspberry -> occhi, movimento (Loco -> ESP32/scheda) e verso sulla TV
  intanto il display del busto (sul Pi) mostra: ti sento / capisco / penso, la chat e il livello del microfono.
  Gli eventi del robot (mano stretta, motore caldo...) tornano al cervello, che reagisce.

Uso (dalla cartella robot):
    python assistente_robot.py --pi ws://192.168.1.188:8765/       # robot sul Raspberry
    python assistente_robot.py                                      # robot simulato su questo PC
    python assistente_robot.py --tastiera                           # senza microfono: scrivi le frasi
Opzioni: --mic Kinect  --stt base|small  --api http://127.0.0.1:5000/v1  --model ...  --voce-pc (test: la risposta
         a parole esce dalle casse del PC; sul robot vero non c'e' voce)  --cam http://192.168.1.188:8080/snapshot.jpg
"""
import argparse
import json
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))          # assistente.py e walle_brain.py di ieri

from common import load_config, make_log  # noqa: E402
from pc.cervello import Cervello, pick_model  # noqa: E402
from pc.robot_client import RobotClient  # noqa: E402

log = make_log("assistente", "\033[96m")
REACT = {"FORZA": "qualcuno ti stringe/spinge: {parte} (forza {val} kg*cm)",
         "TEMP_ALTA": "il motore {parte} e' troppo caldo ({val} C) e si e' spento per sicurezza",
         "NON_RISPONDE": "il motore {parte} non risponde piu'",
         "COMPORTAMENTO_FALLITO": "il movimento '{comportamento}' non e' riuscito: {motivo}"}


def main():
    cfg = load_config()
    ap = argparse.ArgumentParser()
    ap.add_argument("--pi", default=f"ws://127.0.0.1:{cfg['pc']['porta']}/")
    ap.add_argument("--chiave", default=cfg["pc"]["chiave"])
    ap.add_argument("--api", default="http://127.0.0.1:5000/v1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--mic", default="Kinect")
    ap.add_argument("--thr", type=float, default=0.002)
    ap.add_argument("--stt", default="large-v3-turbo")
    ap.add_argument("--wake", default="wall-e")
    ap.add_argument("--conversazione", type=float, default=8.0)
    ap.add_argument("--cam", default=None, help="indirizzo della foto della camera (default: quella del Pi indicato in --pi); '' per non usarla")
    ap.add_argument("--tastiera", action="store_true")
    ap.add_argument("--voce-pc", action="store_true")
    ap.add_argument("--non-reagire", action="store_true", help="non reagire da solo agli eventi del robot")
    args = ap.parse_args()
    if args.cam is None:
        from urllib.parse import urlparse as _up
        args.cam = f"http://{_up(args.pi).hostname}:8080/snapshot.jpg"

    import assistente as asm           # funzioni di ieri: microfono, Whisper, wake word
    import walle_brain as wb
    stop_words = wb.load_commands()["stop"]

    # ---------------------------------------------------------------- robot
    events = queue.Queue()
    autonomia = [None]

    def on_event(e):
        if e["evt"] == "STATO":
            return
        if autonomia[0] is not None:
            autonomia[0].evento(e)
        extra = {k: v for k, v in e.items() if k not in ("v", "t", "ts", "id", "evt", "_ricevuto")}
        log(f"   <- {e['evt']} {json.dumps(extra, ensure_ascii=False)}")
        if not args.non_reagire and e["evt"] in REACT:
            try:
                events.put(REACT[e["evt"]].format(**{k: e.get(k, "?") for k in ("parte", "val", "comportamento", "motivo")}))
            except (KeyError, IndexError):
                pass

    robot = RobotClient(args.pi, args.chiave, on_event=on_event, log=log)
    for i in range(60):
        try:
            cat = robot.connect()
            break
        except Exception as ex:                 # anche WsClosed / risposta non valida, non solo OSError: il Pi puo' chiudere l'handshake
            if i == 0:
                log(f"aspetto il robot su {args.pi} ... ({ex})")
            time.sleep(1)
    else:
        sys.exit("Robot non raggiungibile.")
    log(f"robot collegato: {len(cat['comportamenti'])} comportamenti, {len(cat['emozioni'])} emozioni, {len(cat['suoni'])} suoni")
    robot.show("avvio", "Mi preparo…", "PC collegato", "sys")
    def ricollegato():
        if autonomia[0] is not None and robot.catalogo:
            autonomia[0].aggiorna_catalogo(robot.catalogo)          # il Pi puo' essere stato aggiornato nel frattempo
        robot.show("ascolto", "", "PC ricollegato", "sys")
    robot.keep_connected(on_reconnect=ricollegato)

    # ---------------------------------------------------------------- cervello
    model = pick_model(args.api, args.model)
    brain = Cervello(args.api, model, cat, parla=True)
    log(f"LLM: {model}")
    from urllib.parse import urlparse
    from pc.autonomia import Autonomia
    cam_url = f"http://{urlparse(args.pi).hostname}:{cat.get('camera_porta', 8080)}/stream"
    auto = Autonomia(robot, args.api, cat, cam_url, parla=True, log=log)
    auto.brain = brain
    autonomia[0] = auto

    def precarica():
        try:
            auto._visione()                 # visione pronta prima della prima missione
            log("visione pronta")
        except Exception as ex:
            log("visione non disponibile (le missioni non partiranno):", ex)
    threading.Thread(target=precarica, daemon=True).start()
    voice = asm.Voice(None) if args.voce_pc else None
    lock = threading.Lock()
    state = {"conv_until": 0.0}
    # quando WALL-E fa una domanda ("come ti chiami?") la risposta va ascoltata anche senza dire "Wall-E" prima
    auto.on_dialogo = lambda s: state.__setitem__("conv_until", max(state["conv_until"], time.time() + s))

    def act(text, from_robot=False):
        with lock:
            image = None
            if args.cam and not from_robot and any(w in text.lower() for w in asm.VISION_WORDS):
                try:
                    image = asm.grab_frame_b64(args.cam)
                    robot.show(chat="(guardo con la camera)", tipo="sys")
                except Exception as ex:
                    log("camera non raggiungibile:", ex)
            if not auto.in_missione:
                robot.show("penso", "Sto pensando…")
            try:
                plan = auto.ascolta(text, from_robot, image)
            except Exception as ex:
                log("errore LLM:", ex)
                robot.show("errore", "L'IA non risponde", f"! IA: {ex}", "err")
                return
            if plan and plan["parla"]:
                robot.show(chat="WALL-E: " + plan["parla"], tipo="say")
                if voice:
                    voice.say(plan["parla"])
            state["conv_until"] = time.time() + args.conversazione
            robot.show("ascolto", "")

    recenti = {}

    def reactions():
        while True:
            txt = events.get()
            if auto.in_missione:             # durante una missione gli eventi li gestisce il regista
                continue
            # stesso evento ripetuto = non reagisco di nuovo per 2 minuti; e un guasto di un dispositivo scollegato non lo risolve l'LLM
            ora = time.time()
            if ora - recenti.get(txt, 0) < 120 or "SCOLLEGATO" in txt or "TIMEOUT" in txt:
                continue
            recenti[txt] = ora
            log(f"   (reagisco: {txt})")
            act(txt, from_robot=True)
    threading.Thread(target=reactions, daemon=True).start()

    def is_stop(text):
        return len(wb.norm(text).split()) <= 4 and wb.has_stop_word(text, stop_words)

    # ---------------------------------------------------------------- microfono: apertura automatica
    lis = None
    if not args.tastiera:
        import libera_mic
        for tentativo in range(4):
            try:
                asm.single_instance()
                lis = asm.open_microphone(args.mic, args.thr, log)
                break
            except SystemExit as ex:
                log(f"microfono: {ex}")
                robot.show("errore", "Microfono Kinect non disponibile", f"! microfono: riprovo ({tentativo + 1}/4)", "err")
                libera_mic.libera(log)          # chiude copie vecchie che lo occupano
                time.sleep(2)
        if lis is None:
            log("Microfono non disponibile: passo alla tastiera (scrivi le frasi qui).")
            robot.show("errore", "Microfono assente: scrivi sul PC", "! niente microfono: uso la tastiera", "err")
            args.tastiera = True

    # ---------------------------------------------------------------- tastiera
    if args.tastiera:
        robot.show("ascolto", "scrivi sul PC", "pronto: scrivi le frasi sul PC", "sys")
        print("Scrivi una frase per WALL-E (vuoto per uscire)")
        for line in sys.stdin:
            text = line.strip()
            if not text:
                break
            robot.show(chat=f"› {text}", tipo="user")
            if is_stop(text):
                auto.stop()
            else:
                act(text)
        robot.close()
        return

    # ---------------------------------------------------------------- microfono
    robot.show("avvio", "Carico il riconoscimento vocale…")
    from pc.voce import _cuda_dll_path
    _cuda_dll_path()                    # senza, Whisper ripiega sulla CPU
    stt = asm.load_whisper(args.stt)
    lis.on_voice = lambda: robot.show("voce", "Ti sento…")

    def mic_levels():
        last = -1.0
        while True:
            time.sleep(0.12)
            lv = round(min(1.0, lis.last_level * 25), 2)
            if abs(lv - last) >= 0.03:
                robot.notify("mic", livello=lv)
                last = lv
    threading.Thread(target=mic_levels, daemon=True).start()
    robot.show("ascolto", "", "pronto: di' “Wall-E” e parla", "sys")
    log("pronto: di' 'Wall-E' e parla")

    with lis.stream:
        while True:
            if state.pop("svuota_audio", False):
                lis.flush()
            audio = lis.phrase(wait=1.0)
            if audio is None:
                continue
            robot.show("trascrivo", "Capisco le parole…")
            text = asm.transcribe(stt, audio)
            if not text or asm.HALLUCINATIONS.search(text):
                robot.show("ascolto", "")
                continue
            woke, rest = asm.split_wake(text, args.wake)
            log(f"[sento] {text!r}" + ("  <- WAKE" if woke else ""))
            if is_stop(text):
                robot.show("ascolto", "", f"› {text}", "user")
                auto.stop()
                continue
            if not woke:
                if time.time() < state["conv_until"]:
                    rest = text
                else:
                    robot.show("ascolto", "", f"› {text}  (non usata)", "ign")
                    continue
            if not rest.strip():
                robot.show("ascolto", "Dimmi pure…", f"› {text}", "user")
                audio = lis.phrase(wait=6, max_len=12)
                if audio is None:
                    robot.show("ascolto", "")
                    continue
                robot.show("trascrivo", "Capisco le parole…")
                rest = asm.transcribe(stt, audio)
                if not rest:
                    robot.show("ascolto", "")
                    continue
            robot.show(chat=f"› {rest}", tipo="user")
            if state.get("occupato"):
                robot.show(chat="(sto ancora finendo la richiesta di prima)", tipo="sys")
                continue

            # La richiesta (LLM, visione, animazioni) puo' durare decine di secondi: va in un thread, cosi' il microfono resta libero
            # e un "stop" detto nel frattempo viene sentito SUBITO (prima restava in coda fino a fine richiesta).
            def lavora(frase=rest):
                state["occupato"] = True
                try:
                    act(frase)
                except Exception as ex:
                    log("errore nella richiesta:", repr(ex))
                finally:
                    state["occupato"] = False
                    state["svuota_audio"] = True       # il flush lo fa il thread del microfono (non so se lis sia thread-safe)
            threading.Thread(target=lavora, daemon=True).start()


if __name__ == "__main__":
    main()

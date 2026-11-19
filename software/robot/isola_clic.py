#!/usr/bin/env python3
"""ISOLA IL CLIC: accende UN pezzo del software di WALL-E alla volta e tu premi  C  (o Invio) quando senti il clic.
Alla fine dice in quale fase compare il clic: cosi' si scopre quale parte del programma lo provoca.

    python isola_clic.py                    # tutte le fasi (circa 8 minuti)
    python isola_clic.py --fasi silenzio,mic,whisper     # solo alcune
    python isola_clic.py --secondi 60       # durata di ogni fase

Fasi:  silenzio | mic (Kinect aperto, niente altro) | whisper (riconoscimento vocale sulla GPU, a raffica)
       gemma (BIONIC risponde ogni 3 s, come il regista) | visione (YOLO + profondita' a 12 fps dalla camera del Pi)
       rete (collegamento al Raspberry con battito e comandi) | tutto-insieme (mic + whisper + gemma + visione)
Serve BIONIC acceso per gemma/tutto-insieme e il Pi acceso per visione/rete/tutto-insieme (le fasi che non partono
vengono saltate e segnate).
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from common import PI_IP, cartella_dati  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

API = "http://127.0.0.1:5000/v1"
PI = PI_IP


class Fase:
    """Un pezzo di carico: start() lo accende, stop() lo spegne."""
    nome = ""
    descr = ""

    def __init__(self):
        self.ev = threading.Event()

    def start(self):
        self.ev.clear()
        self.prepara()
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        self.ev.set()
        time.sleep(0.5)
        self.chiudi()

    def prepara(self):
        pass

    def chiudi(self):
        pass

    def run(self):
        pass


class Silenzio(Fase):
    nome, descr = "silenzio", "niente di acceso (confronto)"


class Mic(Fase):
    nome, descr = "mic", "microfono Kinect aperto (4 canali), nessun altro calcolo"

    def prepara(self):
        import sounddevice as sd
        idx = [i for i, d in enumerate(sd.query_devices()) if "Kinect" in d["name"] and d["max_input_channels"] > 0
               and sd.query_hostapis(d["hostapi"])["name"] == "Windows WASAPI"]
        if not idx:
            raise RuntimeError("Kinect non trovato")
        d = sd.query_devices(idx[0])
        self.stream = sd.InputStream(device=idx[0], channels=min(4, d["max_input_channels"]), samplerate=int(d["default_samplerate"]),
                                     callback=lambda *a: None)
        self.stream.start()

    def chiudi(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass


class Whisper(Fase):
    nome, descr = "whisper", "Whisper large-v3-turbo sulla GPU, una trascrizione ogni 1,5 s"

    def prepara(self):
        import numpy as np
        import assistente as asm
        from pc.voce import _cuda_dll_path
        _cuda_dll_path()
        self.np, self.asm = np, asm
        self.m = asm.load_whisper("large-v3-turbo")

    def run(self):
        while not self.ev.is_set():
            x = (self.np.random.randn(self.asm.SR * 3) * 0.05).astype(self.np.float32)
            try:
                self.asm.transcribe(self.m, x)
            except Exception:
                pass
            self.ev.wait(1.5)

    def chiudi(self):
        self.m = None


class Gemma(Fase):
    nome, descr = "gemma", "Gemma 4 12B risponde ogni 3 s (come il regista)"

    def prepara(self):
        from pc.cervello import pick_model
        self.model = pick_model(API)

    def run(self):
        body = lambda: json.dumps({"model": self.model, "max_tokens": 120, "temperature": 0.4, "reasoning_effort": "none",
                                   "messages": [{"role": "user", "content": "Descrivi in due frasi una stanza con un tavolo."}]}).encode()
        while not self.ev.is_set():
            try:
                urllib.request.urlopen(urllib.request.Request(API + "/chat/completions", body(), {"Content-Type": "application/json"}),
                                       timeout=60).read()
            except Exception:
                pass
            self.ev.wait(3.0)


class Visione(Fase):
    nome, descr, fps = "visione", "YOLO + profondita' a 12 fps (tetto, come ora) sulla camera del Pi", 12

    def prepara(self):
        from pc.percezione import MjpegReader, Percezione
        self.reader = MjpegReader(f"http://{PI}:8080/stream")
        self.perc = Percezione(profondita="fusione", max_fps=self.fps)
        for _ in range(60):
            if self.reader.jpg:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("la camera del Pi non risponde")
        self.stop_ev = threading.Event()

    def run(self):
        self.perc.run(self.reader, None, self.stop_ev)

    def chiudi(self):
        try:
            self.stop_ev.set()
            self.reader.stop()
        except Exception:
            pass


class VisioneMax(Visione):
    nome, descr, fps = "visione-max", "visione SENZA tetto di fps: la GPU lavora di continuo (carico costante)", 0


class VisioneBassa(Visione):
    nome, descr, fps = "visione-4", "visione a soli 4 fps", 4


_PERC = {}


def _percezione():
    """Una sola Percezione condivisa dai 'pezzi' (caricarla costa ~10 s) + un'immagine finta (niente camera, niente rete)."""
    if "p" not in _PERC:
        import cv2
        import numpy as np
        from pc.percezione import Percezione
        _PERC["p"] = Percezione(profondita="fusione", max_fps=0)
        rng = np.random.default_rng(1)
        base = (rng.random((12, 16, 3)) * 255).astype("uint8")
        _PERC["img"] = cv2.resize(base, (640, 480), interpolation=cv2.INTER_CUBIC)
        _PERC["jpg"] = cv2.imencode(".jpg", _PERC["img"])[1].tobytes()
    return _PERC["p"], _PERC["img"], _PERC["jpg"]


class Pezzo(Fase):
    """Un SOLO pezzo della visione, 12 volte al secondo, su un'immagine finta in memoria (niente camera, niente rete)."""
    fps = 12

    def prepara(self):
        self.p, self.img, self.jpg = _percezione()

    def lavoro(self):
        pass

    def run(self):
        per = 1.0 / self.fps
        while not self.ev.is_set():
            t0 = time.perf_counter()
            try:
                self.lavoro()
            except Exception as ex:
                print("   errore:", ex)
                return
            self.ev.wait(max(0.0, per - (time.perf_counter() - t0)))


class PzDecode(Pezzo):
    nome, descr = "pz-decode", "SOLO decodifica JPEG sulla CPU (12/s), la GPU non fa niente"

    def lavoro(self):
        import cv2
        import numpy as np
        cv2.imdecode(np.frombuffer(self.jpg, np.uint8), cv2.IMREAD_COLOR)


class PzCopie(Pezzo):
    nome, descr = "pz-copie", "SOLO copie CPU<->GPU (12/s), nessun calcolo"

    def lavoro(self):
        x = self.p.torch.from_numpy(self.img).to(self.p.device)
        x.float().mul_(0.5).cpu().numpy()


class PzYolo(Pezzo):
    nome, descr = "pz-yolo", "SOLO YOLO oggetti (12/s)"

    def lavoro(self):
        self.p._yolo(self.p.det, self.img)


class PzDepth(Pezzo):
    nome, descr = "pz-depth-da", "SOLO Depth Anything (12/s)"

    def lavoro(self):
        with self.p.torch.inference_mode():
            self.p._small(self.p.da(pixel_values=self.p._da_input(self.img)).predicted_depth[0])


class PzYoloDepth(Pezzo):
    nome, descr = "pz-yolo-depth", "SOLO YOLO depth in metri (12/s)"

    def lavoro(self):
        self.p._small(self.p._yolo(self.p.dep, self.img).depth.data)


class PzAnalisi(Pezzo):
    nome, descr = "pz-analisi", "analisi COMPLETA di un fotogramma finto (YOLO + profondita' + calcoli), 12/s, senza camera e senza rete"

    def lavoro(self):
        self.p.analyze(self.img)


def _fill_fase(liv):
    class PzFill(Pezzo):
        nome = f"pz-fill-{int(liv * 100)}"
        descr = f"analisi completa a 12/s + RIEMPIMENTO a carico costante livello {liv} (la GPU non resta mai ferma)"

        def prepara(self):
            super().prepara()
            from pc.carico_costante import CaricoCostante
            self.fill = CaricoCostante(self.p.torch, self.p.device, liv)
            self.fill.start()
            time.sleep(1.5)

        def lavoro(self):
            with self.fill.priorita():
                self.p.analyze(self.img)

        def chiudi(self):
            self.fill.stop()
    return PzFill


PzFill0, PzFill15, PzFill30, PzFill45 = (_fill_fase(x) for x in (0.0, 0.15, 0.3, 0.45))


class SoloCamera(Fase):
    nome, descr = "solo-camera", "SOLO lo stream video del Pi letto e basta (rete + buffer), nessuna analisi, GPU ferma"

    def prepara(self):
        from pc.percezione import MjpegReader
        self.reader = MjpegReader(f"http://{PI}:8080/stream")
        for _ in range(60):
            if self.reader.jpg:
                return
            time.sleep(0.2)
        raise RuntimeError("la camera del Pi non risponde")

    def chiudi(self):
        self.reader.stop()


class CameraDecode(Fase):
    nome, descr = "camera-decode", "stream del Pi + decodifica JPEG di ogni fotogramma (CPU), nessuna analisi"

    def prepara(self):
        SoloCamera.prepara(self)

    def run(self):
        import cv2
        import numpy as np
        last = -1
        while not self.ev.is_set():
            if self.reader.n != last and self.reader.jpg:
                last = self.reader.n
                cv2.imdecode(np.frombuffer(self.reader.jpg, np.uint8), cv2.IMREAD_COLOR)
            else:
                time.sleep(0.005)

    def chiudi(self):
        self.reader.stop()


class Rete(Fase):
    nome, descr = "rete", "collegamento al Raspberry (battito, telemetria, un movimento ogni 3 s)"

    def prepara(self):
        from pc.robot_client import RobotClient
        cfg = json.load(open(os.path.join(HERE, "config", "robot.json"), encoding="utf-8"))
        self.r = RobotClient(f"ws://{PI}:8765/", cfg["pc"]["chiave"], log=lambda *a: None)
        self.r.connect(timeout=4)

    def run(self):
        n = 0
        while not self.ev.is_set():
            self.r.muovi({"smart_servo_1": 10 if n % 2 else -10}, 600)
            n += 1
            self.ev.wait(3.0)

    def chiudi(self):
        try:
            self.r.muovi({"smart_servo_1": 0}, 600)
            self.r.close()
        except Exception:
            pass


class Insieme(Fase):
    nome, descr = "tutto-insieme", "mic + whisper + gemma + visione + rete insieme (come il robot vero)"

    def prepara(self):
        self.parti = []
        for cls in (Mic, Whisper, Gemma, Visione, Rete):
            f = cls()
            try:
                f.prepara()
                self.parti.append(f)
            except Exception as ex:
                print(f"   (salto {cls.nome}: {ex})")

    def run(self):
        for f in self.parti:
            threading.Thread(target=f.run, daemon=True).start()

    def chiudi(self):
        for f in self.parti:
            f.ev.set()
            f.chiudi()


FASI = {c.nome: c for c in (Silenzio, Mic, Whisper, Gemma, Visione, VisioneMax, VisioneBassa, PzDecode, PzCopie, PzYolo, PzDepth, PzYoloDepth, PzAnalisi, PzFill0, PzFill15, PzFill30, PzFill45, SoloCamera, CameraDecode, Rete, Insieme)}
ORDINE = ["silenzio", "mic", "whisper", "gemma", "visione", "visione-max", "visione-4", "pz-decode", "pz-copie", "pz-yolo", "pz-depth-da", "pz-yolo-depth", "pz-analisi", "pz-fill-0", "pz-fill-15", "pz-fill-30", "pz-fill-45", "solo-camera", "camera-decode", "rete", "tutto-insieme"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fasi", default=",".join(ORDINE))
    ap.add_argument("--secondi", type=int, default=75)
    a = ap.parse_args()
    clic = {}
    cur = {"nome": None}
    stop = threading.Event()

    def tasti():
        import msvcrt
        while not stop.is_set():
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch.lower() in ("c", "\r", " ") and cur["nome"]:
                    clic.setdefault(cur["nome"], []).append(round(time.time() - cur["t0"], 1))
                    print(f"   >> clic #{sum(len(v) for v in clic.values())} ({cur['nome']}, a {clic[cur['nome']][-1]} s)")
                elif ch == "\x03":
                    stop.set()
            time.sleep(0.05)
    threading.Thread(target=tasti, daemon=True).start()
    print("Premi  C  (o Invio) ogni volta che senti il clic. Ascolta il PC da vicino.\nParto tra 5 secondi...")
    time.sleep(5)
    saltate = {}
    for nome in [x.strip() for x in a.fasi.split(",") if x.strip() in FASI]:
        if stop.is_set():
            break
        f = FASI[nome]()
        cur["nome"] = None
        print(f"\n=== FASE '{nome}': {f.descr}")
        try:
            f.start()
        except Exception as ex:
            print(f"   saltata: {ex}")
            saltate[nome] = str(ex)
            continue
        cur["nome"], cur["t0"] = nome, time.time()
        clic.setdefault(nome, [])
        for s in range(a.secondi):
            if stop.is_set():
                break
            time.sleep(1)
        cur["nome"] = None
        f.stop()
        time.sleep(3)                          # pausa: lascia calmare tutto prima della fase dopo
    stop.set()
    print("\n===== RISULTATO =====")
    for nome in ORDINE:
        if nome in clic:
            n = len(clic[nome])
            print(f"  {nome:14} {n:3d} clic" + (f"   (a {clic[nome][:6]} s)" if n else ""))
        elif nome in saltate:
            print(f"  {nome:14} saltata: {saltate[nome]}")
    sosp = [n for n in ORDINE if clic.get(n)]
    if not sosp:
        print("Nessun clic in nessuna fase: se il clic c'e' col robot vero, dipende da come lavorano le parti INSIEME o dal Pi / dalla TV.")
    elif "silenzio" in sosp:
        print("Clic anche a PC fermo in questa prova: non e' il software (riprova a tenere il PC a riposo piu' a lungo).")
    else:
        print(f"Clic nelle fasi: {', '.join(sosp)}. La prima dell'elenco e' il colpevole piu' probabile.")
    out = os.path.join(cartella_dati("dati", "monitor"), time.strftime("isola-clic-%Y%m%d-%H%M%S.json"))
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        json.dump({"clic": clic, "saltate": saltate}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("Salvato in", out)
    except OSError:
        pass


if __name__ == "__main__":
    main()

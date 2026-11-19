#!/usr/bin/env python3
"""WALL-E - assistente vocale stile Alexa.

  microfono Kinect -> wake word -> STT (faster-whisper) -> IA (BIONIC) capisce il senso
      -> suona un verso dell'emozione giusta (dai suoni di Audio Studio), oppure avvia un'animazione
      -> se serve risponde anche a voce (voce Windows) sulle casse ASUS

"Wall-E, io ti odio"  -> reazione triste/arrabbiata.   "Wall-E, vai avanti" -> animazione Movimento in ripetizione
finche' non dici "stop".  Se chiedi di vedere ("cosa vedi?") allega un frame dalla camera del Raspberry.
Descrizioni e frasi chiave si cambiano in comandi_voce.json.

Uso:
  python assistente.py                 # avvia l'assistente
  python assistente.py --list          # elenca i dispositivi audio
  python assistente.py --test-mic      # mostra il livello del microfono (parla e guarda i numeri)
  python assistente.py --test-voice    # fa parlare WALL-E dalle casse
  python assistente.py --tastiera      # prova senza microfono: scrivi le frasi
  python assistente.py --testo "vai avanti" --dopo 8
  python assistente.py --tastiera --solo-decisione   # vede cosa decide l'IA, senza suonare
Richiede: faster-whisper sounddevice numpy pywin32 pillow (gia' installati tranne forse pillow)
"""
import argparse
import base64
import difflib
import io
import json
import os
import queue
import re
import sys
import tempfile
import threading
import time
import urllib.request
import wave

import numpy as np
import sounddevice as sd

import audiofx as fxm
import walle_brain as wb

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

SR = 16000
BLOCK = 480  # 30 ms
VISION_WORDS = ("vedi", "guarda", "davanti", "inquadr", "telecamera", "camera", "immagine", "foto",
                "che cosa e", "cos'e questo", "cosa ho in mano", "mi vedi", "chi sono")


# ------------------------------------------------------------------ dispositivi
def find_device(substr, kind):
    """Cerca un dispositivo per nome, preferendo WASAPI, poi MME. kind = 'input' | 'output'."""
    key = f"max_{kind}_channels"
    best = None
    for i, d in enumerate(sd.query_devices()):
        if d[key] > 0 and substr.lower() in d["name"].lower():
            api = sd.query_hostapis(d["hostapi"])["name"]
            rank = {"Windows WASAPI": 0, "MME": 1}.get(api, 2) if kind == "input" else \
                   {"MME": 0, "Windows WASAPI": 1}.get(api, 2)
            if best is None or rank < best[0]:
                best = (rank, i)
    if best is None:
        raise SystemExit(f"Dispositivo audio '{substr}' ({kind}) non trovato. Usa --list.")
    return best[1]


def list_devices():
    for i, d in enumerate(sd.query_devices()):
        api = sd.query_hostapis(d["hostapi"])["name"]
        print(f"{i:3d} {api:18s} in={d['max_input_channels']} out={d['max_output_channels']}  {d['name']}")


# ------------------------------------------------------------------ TTS
class VoiceLinux:
    """Voce su Linux: espeak-ng (dnf/apt install espeak-ng) scrive un wav e lo si suona come su Windows. Senza espeak-ng resta muta."""
    def __init__(self, out_device, voice_name="it", rate=1):
        import shutil
        self.exe = shutil.which("espeak-ng") or shutil.which("espeak")
        self.out = out_device
        self.rate = 160 + 15 * int(rate)
        if not self.exe:
            print("TTS: espeak-ng non installato, le risposte a voce restano solo scritte")

    def synth(self, text):
        import subprocess
        path = os.path.join(tempfile.gettempdir(), "walle_tts.wav")
        subprocess.run([self.exe, "-v", "it", "-s", str(self.rate), "-w", path, text], capture_output=True, timeout=30)
        with wave.open(path, "rb") as w:
            return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16), w.getframerate()

    def say(self, text):
        if not self.exe:
            return
        data, sr = self.synth(text)
        sd.play(data, sr, device=self.out)
        sd.wait()


class Voice:
    def __new__(cls, *a, **k):
        if os.name != "nt":                      # SAPI esiste solo su Windows
            return VoiceLinux(*a, **k)
        return super().__new__(cls)

    def __init__(self, out_device, voice_name="Elsa", rate=1):
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        self.win32 = win32com.client
        self.v = win32com.client.Dispatch("SAPI.SpVoice")
        for tok in self.v.GetVoices():
            if voice_name.lower() in tok.GetDescription().lower():
                self.v.Voice = tok
                break
        self.v.Rate = rate
        self.out = out_device

    def synth(self, text):
        path = os.path.join(tempfile.gettempdir(), "walle_tts.wav")
        st = self.win32.Dispatch("SAPI.SpFileStream")
        fmt = self.win32.Dispatch("SAPI.SpAudioFormat")
        fmt.Type = 22  # 22 kHz, 16 bit, mono
        st.Format = fmt
        st.Open(path, 3)
        self.v.AudioOutputStream = st
        self.v.Speak(text)
        st.Close()
        with wave.open(path, "rb") as w:
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            return data, w.getframerate()

    def say(self, text):
        data, sr = self.synth(text)
        sd.play(data, sr, device=self.out)
        sd.wait()


def beep(device):
    t = np.linspace(0, 0.12, int(44100 * 0.12), False)
    tone = (np.sin(2 * np.pi * 880 * t) * 0.25 * 32767).astype(np.int16)
    sd.play(tone, 44100, device=device)
    sd.wait()


# ------------------------------------------------------------------ STT
def load_whisper(name):
    # modelli grandi nella cartella dati (D:\WALL-E sul PC di casa, ~/WALL-E-dati su Linux; WALLE_DATI_BASE la cambia), non su C:
    base = os.environ.get("WALLE_DATI_BASE") or (r"D:\WALL-E" if os.name == "nt" and os.path.isdir(r"D:\WALL-E")
                                                 else os.path.join(os.path.expanduser("~"), "WALL-E-dati"))
    if os.path.isdir(os.path.join(base, "hf")):
        os.environ.setdefault("HF_HOME", os.path.join(base, "hf"))
    from faster_whisper import WhisperModel
    try:
        m = WhisperModel(name, device="cuda", compute_type="float16")
        segs, _ = m.transcribe((np.random.randn(SR * 2) * 0.1).astype(np.float32), language="it")
        list(segs)  # forza davvero l'uso della GPU (il generatore e' pigro)
        print(f"STT: faster-whisper '{name}' su GPU")
        return m
    except Exception as ex:
        print(f"STT: GPU non disponibile ({str(ex)[:60]}...), uso la CPU")
        return WhisperModel(name, device="cpu", compute_type="int8")


PROMPT_STT = ("Wall-E, Wall-E. Conversazione in italiano con un piccolo robot: vai avanti, fermati, stop, cosa vedi, ciao. "
              "Comandi ai motori: porta servo_1 a 45, servo tre a trenta gradi, braccio stepper destro a cento, "
              "braccio_stepper_sinistro a venti, cingolo destro avanti, cingolo_sinistro indietro, smart servo tre, "
              "gomito destro, braccio sinistro, alza, abbassa.")


def transcribe(model, audio):
    """Whisper grande + filtri contro le frasi inventate (rumore trascritto come parole)."""
    peak = float(np.abs(audio).max()) or 1.0
    audio = (audio / peak * 0.7).astype(np.float32)  # normalizza: il Kinect e' molto basso
    segs, _ = model.transcribe(audio, language="it", beam_size=5, vad_filter=True,
                               vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 200},
                               condition_on_previous_text=False, temperature=0.0,
                               initial_prompt=PROMPT_STT, no_speech_threshold=0.5,
                               log_prob_threshold=-1.0, compression_ratio_threshold=2.2,
                               hallucination_silence_threshold=1.0, word_timestamps=True)
    ok = [s.text.strip() for s in segs if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0]
    text = " ".join(ok).strip()
    if text.lower().strip(" .,!?") in ("", PROMPT_STT.lower().strip(" .,!?")) or PROMPT_STT[:30].lower() in text.lower():
        return ""                                    # ha ripetuto il suggerimento: non ha sentito niente
    return text


# ------------------------------------------------------------------ wake word
def norm(text):
    text = text.lower()
    text = re.sub(r"[^a-z0-9àèéìòù' ]", " ", text.replace("-", ""))
    return re.sub(r"\s+", " ", text).strip()


WAKE_ALIASES = ["walle", "wale", "wally", "wali", "walli", "uolli", "valle", "vali", "volle", "uole",
                "wall e", "ual e", "uol i"]


def split_wake(text, wake):
    """Se nel testo c'e' la wake word ritorna (True, resto della frase), altrimenti (False, '')."""
    words = norm(text).split()
    targets = {norm(wake)} | set(WAKE_ALIASES)
    for i, w in enumerate(words[:6]):          # la wake word sta all'inizio
        for cand in (w, w + (words[i + 1] if i + 1 < len(words) else "")):
            c = cand.replace(" ", "")
            if any(difflib.SequenceMatcher(None, c, t.replace(" ", "")).ratio() >= 0.78 for t in targets):
                used = 2 if cand != w else 1
                return True, " ".join(words[i + used:])
    return False, ""


# ------------------------------------------------------------------ LLM
def http_json(url, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def pick_model(api, wanted):
    if wanted:
        return wanted
    models = [m["id"] for m in http_json(api + "/models")["data"] if "embed" not in m["id"].lower()]
    for key in ("qwen2.5-vl", "qwen3-vl", "gemma-3", "-vl"):
        for m in models:
            if key in m.lower():
                return m
    return models[0]


def grab_frame_b64(cam_url, size=768):
    from PIL import Image
    jpg = urllib.request.urlopen(cam_url, timeout=6).read()
    im = Image.open(io.BytesIO(jpg)).convert("RGB")
    im.thumbnail((size, size))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode()


def clean_for_speech(t):
    t = re.sub(r"[*_`#>]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


# ------------------------------------------------------------------ ascolto
class Listener:
    """Legge il microfono e restituisce frasi (segmenti di voce) con un VAD a energia adattivo."""

    def __init__(self, device, channels, thr_floor):
        self.q = queue.Queue()
        self.ch = channels
        self.floor = thr_floor
        self.noise = 0.0005
        self.noise_k = 4.0         # soglia voce = max(floor, rumore * noise_k)
        self.last_level = 0.0
        self.on_voice = None      # chiamata quando inizia una frase
        self.stream = sd.InputStream(device=device, channels=channels, samplerate=SR,
                                     blocksize=BLOCK, dtype="float32", callback=self._cb)

    def _cb(self, indata, frames, t, status):
        self.q.put(indata.mean(axis=1).copy())

    def flush(self):
        while not self.q.empty():
            self.q.get_nowait()

    def level(self, blk):
        return float(np.sqrt((blk ** 2).mean()))

    def phrase(self, wait=None, max_len=10.0):
        """Aspetta una frase. wait = secondi massimi di attesa della voce (None = per sempre)."""
        start = time.time()
        buf, speaking, last_voice = [], False, 0.0
        pre = []
        while True:
            try:
                blk = self.q.get(timeout=0.5)
            except queue.Empty:
                if wait is not None and not speaking and time.time() - start > wait:
                    return None
                continue
            lv = self.level(blk)
            self.last_level = lv
            thr = max(self.floor, self.noise * self.noise_k)
            now = time.time()
            if lv > thr:
                if not speaking:
                    speaking, buf = True, list(pre)
                    if self.on_voice:
                        self.on_voice()
                last_voice = now
            elif not speaking:
                self.noise = 0.98 * self.noise + 0.02 * lv  # impara il rumore di fondo
            pre.append(blk)
            pre = pre[-10:]
            if speaking:
                buf.append(blk)
                if now - last_voice > 0.8 or len(buf) * BLOCK / SR > max_len:
                    audio = np.concatenate(buf)
                    if len(audio) / SR < 0.35:       # troppo corto: rumore
                        speaking, buf = False, []
                        continue
                    return audio
            elif wait is not None and now - start > wait:
                return None


def input_candidates(substr):
    """Indici dei microfoni con quel nome, nell'ordine in cui conviene provarli (WASAPI, MME, DirectSound, WDM-KS)."""
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and substr.lower() in d["name"].lower():
            api = sd.query_hostapis(d["hostapi"])["name"]
            out.append(({"Windows WASAPI": 0, "MME": 1, "Windows DirectSound": 2}.get(api, 3), i))
    return [i for _, i in sorted(out)]


_LOCK = None


def single_instance():
    """Una sola copia alla volta puo' usare il microfono: la seconda si ferma con un messaggio chiaro."""
    global _LOCK
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", 47831))
    except OSError:
        raise SystemExit("Un'altra copia di WALL-E (assistente.py o walle_display.py) sta gia' usando il microfono. "
                         "Chiudila e riprova: ne basta una sola.")
    _LOCK = s


def open_microphone(substr, thr, log=print):
    """Apre il microfono provando i vari canali finche' uno parte davvero."""
    cands = input_candidates(substr)
    if not cands:
        raise SystemExit(f"Non trovo il microfono '{substr}'. Controlla che il Kinect sia collegato (python assistente.py --list).")
    last = ""
    for idx in cands:
        d = sd.query_devices(idx)
        api = sd.query_hostapis(d["hostapi"])["name"]
        try:
            lis = Listener(idx, min(4, d["max_input_channels"]), thr)
            lis.stream.start()
            lis.stream.stop()
            log(f"Microfono: [{idx}] {d['name']} ({api}, {min(4, d['max_input_channels'])} canali)")
            return lis
        except Exception as ex:
            last = str(ex)
            log(f"  microfono [{idx}] {api}: non si apre ({last[:70]})")
    raise SystemExit("Non riesco ad aprire il microfono Kinect. Di solito e' occupato da un altro programma "
                     f"(un'altra copia di WALL-E, una chiamata, un registratore). Dettaglio: {last[:120]}")


HALLUCINATIONS = re.compile(r"sottotitoli|amara\.org|grazie per la visione|iscriviti|a cura di", re.I)


def build_parser():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mic", default="Kinect", help="parte del nome del microfono")
    ap.add_argument("--out", default="ASUS", help="parte del nome delle casse")
    ap.add_argument("--wake", default="wall-e")
    ap.add_argument("--stt", default="large-v3-turbo", help="modello whisper: large-v3-turbo (consigliato), small, base")
    ap.add_argument("--api", default="http://127.0.0.1:5000/v1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--cam", default="http://192.168.1.188:8080/snapshot.jpg",
                    help="URL snapshot della camera ('' per disattivare)")
    ap.add_argument("--thr", type=float, default=0.002, help="soglia minima di energia per la voce")
    ap.add_argument("--voice", default="Elsa")
    ap.add_argument("--audio-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Audio MP3"),
                    help="cartella di Audio Studio con walle_studio.json")
    ap.add_argument("--volume", type=float, default=0.72, help="volume dei versi (0-1)")
    ap.add_argument("--muto", action="store_true", help="solo suoni: WALL-E non parla mai")
    ap.add_argument("--conversazione", type=float, default=8.0,
                    help="secondi dopo una reazione in cui non serve ripetere la wake word (0 = sempre)")
    ap.add_argument("--max-loop", type=float, default=600.0, help="durata massima di un'animazione in ripetizione (s)")
    ap.add_argument("--testo", default=None, help="prova senza microfono: reagisce a questa frase")
    ap.add_argument("--dopo", type=float, default=10.0, help="con --testo: secondi prima di fermare un'animazione in ripetizione")
    ap.add_argument("--tastiera", action="store_true", help="prova senza microfono: scrivi le frasi")
    ap.add_argument("--solo-decisione", action="store_true", help="mostra cosa decide l'IA senza riprodurre nulla")
    ap.add_argument("--senza-mic", action="store_true", help="(display) parti senza microfono: scrivi le frasi nella finestra")
    ap.add_argument("--solo-schermo", action="store_true", help="(display) mostra solo lo schermo verticale, senza il corpo (per il display del robot)")
    ap.add_argument("--senza-bordo", action="store_true", help="(display) finestra senza bordo, trascinabile")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--test-mic", action="store_true")
    ap.add_argument("--test-voice", action="store_true")
    return ap


class Assistant:
    """Tutto quello che fa WALL-E. Manda eventi a una GUI con emit(tipo, **dati):
      status(state, text)   avvio | ascolto | voce | trascrivo | penso | carico | suono | parlo | animazione | pausa
      heard(text, woke, used, seconds)   plan(plan, seconds)   play(label)   say(text)   stopped()   error(text)   ready(...)
    """

    def __init__(self, args, emit=None, typed=False):
        self.args = args
        self.emit = emit or (lambda kind, **k: None)
        self.typed = typed
        self.lis = self.stt = self.bank = self.brain = self.player = self.cmds = None
        self.out_dev = None
        self.model = ""
        self.paused = False
        self.muto = args.muto
        self.alive = True
        self.lock = threading.RLock()
        self.voices = {}
        self.conv_until = 0.0

    # -- utilita'
    def log(self, text):
        print(text, flush=True)

    def status(self, state, text=""):
        self.emit("status", state=state, text=text)

    def idle_status(self):
        if self.bank and self.bank.busy():
            self.status("animazione", self.bank.current_anim)
        else:
            self.status("pausa" if self.paused else "ascolto")

    def _bank_hook(self, state, text):
        self.status(state, text)
        if state == "suono":
            self.emit("play", label=text)

    # -- avvio
    def setup(self):
        a = self.args
        self.status("avvio", "Cerco casse e microfono…")
        self.out_dev = find_device(a.out, "output")
        self.log(f"Casse:     [{self.out_dev}] {sd.query_devices(self.out_dev)['name']}")
        mic_name = "tastiera"
        if not self.typed:
            single_instance()
            self.lis = open_microphone(a.mic, a.thr, self.log)
            self.lis.on_voice = lambda: self.status("voce", "Ti sento…")
            mic_name = sd.query_devices(self.lis.stream.device)["name"]
        self.player = fxm.Player()
        self.player.device = self.out_dev
        self.player.volume = a.volume
        self.bank = wb.SoundBank(a.audio_dir, self.player)
        self.bank.hook = self._bank_hook
        self.cmds = wb.load_commands()
        if not self.typed:
            self.status("avvio", "Carico il riconoscimento vocale…")
            self.stt = load_whisper(a.stt)
        self.status("avvio", "Mi collego all'IA (BIONIC)…")
        self.model = pick_model(a.api, a.model)
        self.brain = wb.Brain(a.api, self.model, self.bank, self.cmds)
        self.log(f"LLM: {self.model} ({a.api})")
        self.log(f"Emozioni con suoni: {', '.join(f'{n} ({len(c)})' for n, c in self.bank.emotions().items())}")
        self.log(f"Animazioni: {', '.join(self.bank.animations())}")
        self.emit("ready", model=self.model, mic=mic_name,
                  out=sd.query_devices(self.out_dev)["name"], emotions=list(self.bank.emotions()),
                  animations=list(self.bank.animations()))
        self.idle_status()

    def set_volume(self, v):
        if self.player:
            self.player.volume = float(v)

    # -- voce
    def speak(self, text):
        text = clean_for_speech(text)
        if not text or self.muto:
            return
        self.log(f"WALL-E dice: {text}")
        self.status("parlo", text)
        self.emit("say", text=text)
        tid = threading.get_ident()
        if tid not in self.voices:                 # SAPI vuole un oggetto per thread
            self.voices[tid] = Voice(self.out_dev, self.args.voice)
        if self.lis:
            self.lis.flush()
        self.voices[tid].say(text)

    def is_stop(self, text):
        words = wb.norm(text).split()
        return len(words) <= 4 and wb.has_stop_word(text, self.cmds["stop"])

    def stop_all(self):
        self.bank.stop()
        self.log("  ■ stop")
        self.emit("stopped")
        self.status("pausa" if self.paused else "ascolto")

    # -- reazione a una frase
    def react(self, text):
        """Capisce la frase e fa la cosa giusta. Ritorna il piano deciso."""
        a = self.args
        with self.lock:
            t0 = time.time()
            image = None
            if a.cam and any(w in text.lower() for w in VISION_WORDS):
                self.status("carico", "Guardo dalla camera…")
                try:
                    image = grab_frame_b64(a.cam)
                except Exception as ex:
                    self.log(f"  (camera non raggiungibile: {ex})")
                    self.emit("error", text=f"Camera non raggiungibile: {ex}")
            self.status("penso", "Sto capendo cosa hai detto…")
            try:
                plan = self.brain.decide(text, image)
            except Exception as ex:
                self.log(f"  errore IA: {ex}")
                self.emit("error", text=f"L'IA non risponde: {ex}")
                self.idle_status()
                return None
            dt = time.time() - t0
            self.emit("plan", plan=plan, seconds=dt)
            self.log(f"  IA ({dt:.1f}s): emozione={plan['emozione']}  azione={plan['azione']}"
                     + (f"  animazione={plan['animazione']}{' (ripete fino a stop)' if plan['ripeti'] else ''}" if plan["animazione"] else "")
                     + (f"  parla={plan['parla']!r}" if plan["parla"] else ""))
            if a.solo_decisione:
                self.idle_status()
                return plan
            if plan["azione"] == "stop":
                self.stop_all()
            elif plan["azione"] == "animazione":
                self.bank.stop()
                self.speak(plan["parla"])
                self.bank.start_animation(plan["animazione"], plan["ripeti"], a.max_loop)
                self.log(f"  ▶ animazione {plan['animazione']}" + ("  (di' \"stop\" per fermarla)" if plan["ripeti"] else ""))
            else:
                self.bank.stop()
                if plan["emozione"]:
                    name = self.bank.play_emotion(plan["emozione"])
                    self.log(f"  ♪ {plan['emozione']}: {name}")
                self.speak(plan["parla"])
            if self.lis and not self.bank.busy():
                time.sleep(0.25)
                self.lis.flush()
            self.conv_until = time.time() + a.conversazione
            self.idle_status()
            return plan

    def handle_text(self, text):
        """Frase scritta (tastiera / finestra): niente wake word."""
        if self.is_stop(text):
            self.stop_all()
        else:
            self.react(text)

    # -- ascolto
    def run_mic(self):
        a, lis = self.args, self.lis
        with lis.stream:
            while self.alive:
                self.idle_status()
                audio = lis.phrase(wait=1.0)
                if audio is None:
                    continue
                if self.paused:
                    continue
                self.status("trascrivo", "Capisco le parole…")
                t0 = time.time()
                text = transcribe(self.stt, audio)
                stt_dt = time.time() - t0
                if not text or HALLUCINATIONS.search(text):
                    continue
                woke, rest = split_wake(text, a.wake)
                self.log(f"[sento] {text!r}" + ("   <- WAKE" if woke else ""))
                if self.is_stop(text) and (self.bank.busy() or woke):
                    self.emit("heard", text=text, woke=woke, used=True, seconds=stt_dt)
                    self.stop_all()
                    lis.flush()
                    continue
                if self.bank.busy() and not woke:
                    self.emit("heard", text=text, woke=False, used=False, seconds=stt_dt)
                    continue                   # sta suonando: ignoro tutto tranne "stop"
                if not woke:
                    if time.time() < self.conv_until:
                        rest = text            # conversazione in corso: non serve ripetere la wake word
                    else:
                        self.emit("heard", text=text, woke=False, used=False, seconds=stt_dt)
                        continue
                elif len(rest.split()) < 1:
                    self.emit("heard", text=text, woke=True, used=True, seconds=stt_dt)
                    beep(self.out_dev)
                    lis.flush()
                    self.status("ascolto", "Dimmi pure…")
                    audio = lis.phrase(wait=6, max_len=12)
                    if audio is None:
                        self.log("  (nessuna frase)")
                        continue
                    self.status("trascrivo", "Capisco le parole…")
                    rest = transcribe(self.stt, audio)
                    self.log(f"[frase] {rest!r}")
                    if not rest:
                        continue
                    self.emit("heard", text=rest, woke=False, used=True, seconds=0.0)
                    self.react(rest)
                    continue
                self.emit("heard", text=text, woke=woke, used=True, seconds=stt_dt)
                self.react(rest)

    def close(self):
        self.alive = False
        if self.bank:
            self.bank.stop()


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.list:
        return list_devices()

    if args.test_voice:
        Voice(find_device(args.out, "output"), args.voice).say("Ciao, sono Wall-E. Se mi senti, le casse funzionano.")
        return

    if args.test_mic:
        in_dev = find_device(args.mic, "input")
        lis = Listener(in_dev, min(4, sd.query_devices(in_dev)["max_input_channels"]), args.thr)
        print("Parla: ogni riga e' il livello (soglia voce = |). Ctrl+C per uscire.")
        with lis.stream:
            while True:
                lv = lis.level(lis.q.get())
                print(f"{lv:.4f} {'#' * min(60, int(lv * 3000))}")
        return

    typed = bool(args.testo or args.tastiera)
    me = Assistant(args, typed=typed)
    me.setup()

    if args.testo:
        me.react(args.testo)
        if me.bank.busy():
            t_end = time.time() + args.dopo
            while me.bank.busy() and time.time() < t_end:
                time.sleep(0.1)
            if me.bank.busy():
                print(f"  ({args.dopo:.0f}s passati: fermo l'animazione)")
                me.bank.stop()
        return
    if args.tastiera:
        print("\nScrivi una frase (Ctrl+C per uscire). \"stop\" ferma le animazioni.\n")
        while True:
            try:
                text = input("Tu: ").strip()
            except EOFError:
                return
            if text:
                me.handle_text(text)

    print(f"\nPronto. Di' \"{args.wake}\" per svegliarmi, poi parla: capisco il senso e reagisco con i miei suoni.")
    print("Se parte un'animazione in ripetizione (es. \"vai avanti\"), di' \"stop\" per fermarla. Ctrl+C per uscire.\n")
    me.run_mic()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCiao!")

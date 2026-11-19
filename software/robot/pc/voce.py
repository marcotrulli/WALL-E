"""Lato PC: VOCE - microfono Kinect -> "Wall-E" -> Whisper, come modulo da usare dentro l'app del PC.

    v = Voce(on_frase=..., on_stop=..., on_fase=..., on_livello=..., log=print)
    v.start()            # thread: ascolta finche' v.stop()

  on_frase(testo)          frase valida (dopo la wake word, o durante una conversazione aperta)
  on_stop(testo)           "stop/basta/fermo..." detto anche senza wake word -> ferma subito
  on_fase(fase, testo)     ascolto | voce | trascrivo | pausa | errore   (per il display del busto)
  on_livello(0-1)          livello del microfono ~8 volte al secondo     (LED del display)
  on_ignorata(testo)       frase sentita ma senza wake word
Usa le funzioni di assistente.py (microfono, Whisper su GPU, wake word) e le parole di stop di comandi_voce.json.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def pulisci(x, sr=16000, noise_s=0.3):
    """Kinect molto basso: passa-alto 120 Hz + riduzione del rumore stimato sui primi 0,3 s (il pre-roll prima della voce)."""
    import numpy as np
    from scipy.signal import butter, sosfilt
    x = sosfilt(butter(4, 120, "highpass", fs=sr, output="sos"), np.asarray(x, dtype=np.float64))
    n, hop = 512, 128
    win = np.hanning(n)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(x, (n, n)), n)[::hop] * win
    spec = np.fft.rfft(frames, axis=1)
    mag, ph = np.abs(spec), np.angle(spec)
    noise = np.median(mag[:max(3, int(noise_s * sr / hop))], axis=0)
    gain = np.clip((mag - 1.5 * noise) / (mag + 1e-9), 0.08, 1.0)
    y = np.fft.irfft(mag * gain * np.exp(1j * ph), n=n, axis=1) * win
    out = np.zeros(len(x) + 2 * n)
    for i, f in enumerate(y):
        out[i * hop:i * hop + n] += f
    return out[n:n + len(x)].astype(np.float32)


def allucinata(t):
    """Whisper su audio debole inventa ripetizioni ('si si si si...'): le scarto."""
    w = t.lower().split()
    if len(w) >= 6 and len(set(w)) <= max(2, len(w) // 5):
        return True
    return any(w[i] == w[i + 1] == w[i + 2] == w[i + 3] for i in range(len(w) - 3))


def _cuda_dll_path():
    """Whisper (ctranslate2) cerca cublas64_12.dll sul PATH: la prendo da PyTorch CUDA, che la contiene gia'.
    Senza, Whisper ripiega sulla CPU (molto piu' lento)."""
    try:
        import torch
        lib = os.path.join(os.path.dirname(torch.__file__), "lib")
        if os.path.exists(os.path.join(lib, "cublas64_12.dll")):
            os.add_dll_directory(lib)
            os.environ["PATH"] = lib + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


class Voce:
    def __init__(self, on_frase, on_stop=None, on_fase=None, on_livello=None, on_ignorata=None, log=print,
                 mic="Kinect", stt="large-v3-turbo", wake="wall-e", thr=0.0007, conversazione=8.0):
        self.on_frase, self.on_stop = on_frase, on_stop or (lambda t: None)
        self.on_fase, self.on_livello = on_fase or (lambda f, t="": None), on_livello or (lambda v: None)
        self.on_ignorata = on_ignorata or (lambda t: None)
        self.log = log
        self.mic, self.stt_name, self.wake, self.thr, self.conv_s = mic, stt, wake, thr, conversazione
        self.alive = False
        self.paused = False
        self.conv_until = 0.0
        self.lis = None

    def start(self):
        if not self.alive:
            self.alive = True
            threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self.alive = False

    def apri_conversazione(self):
        """Dopo una risposta di WALL-E per qualche secondo non serve ripetere 'Wall-E'."""
        self.conv_until = time.time() + self.conv_s

    def _run(self):
        try:
            import assistente as asm
            import walle_brain as wb
            stop_words = wb.load_commands()["stop"]
            self.on_fase("avvio", "Apro il microfono…")
            self.lis = asm.open_microphone(self.mic, self.thr, self.log)
            self.on_fase("avvio", "Carico il riconoscimento vocale…")
            _cuda_dll_path()
            stt = asm.load_whisper(self.stt_name)
        except BaseException as ex:                      # anche SystemExit di assistente.py
            self.alive = False
            self.on_fase("errore", f"microfono non disponibile: {ex}")
            self.log("voce non disponibile:", ex)
            return
        lis = self.lis
        lis.noise_k = 2.5        # il Kinect registra molto basso: soglia piu' sensibile (rumore di fondo ~0,0005)
        lis.on_voice = lambda: self.on_fase("voce", "Ti sento…")

        def levels():
            last = -1.0
            while self.alive:
                time.sleep(0.12)
                lv = round(min(1.0, lis.last_level * 25), 2)
                if abs(lv - last) >= 0.03:
                    self.on_livello(lv)
                    last = lv
        threading.Thread(target=levels, daemon=True).start()

        def is_stop(t):
            return len(wb.norm(t).split()) <= 4 and wb.has_stop_word(t, stop_words)

        self.on_fase("ascolto", "")
        with lis.stream:
            while self.alive:
                try:
                    self._un_giro(lis, asm, wb, stt, is_stop)
                except Exception as ex:             # un errore in UNA frase non deve spegnere il microfono per sempre (alive restava True)
                    self.log(f"[voce] errore, continuo ad ascoltare: {ex!r}")
                    self.on_fase("ascolto", "")
                    time.sleep(0.5)
        self.on_fase("pausa", "microfono spento")

    def _un_giro(self, lis, asm, wb, stt, is_stop):
        """Una frase: ascolta, trascrive, decide se e' uno stop, un comando o va ignorata."""
        audio = lis.phrase(wait=1.0)
        if audio is None or self.paused:
            return
        self.on_fase("trascrivo", "Capisco le parole…")
        text = asm.transcribe(stt, pulisci(audio))
        if not text or asm.HALLUCINATIONS.search(text) or allucinata(text):
            self.on_fase("ascolto", "")
            return
        woke, rest = asm.split_wake(text, self.wake)
        self.log(f"[sento] {text!r}" + ("  <- WAKE" if woke else ""))
        if is_stop(text):
            self.on_fase("ascolto", "")
            self.on_stop(text)
            return
        if not woke:
            if time.time() < self.conv_until:
                rest = text
            else:
                self.on_fase("ascolto", "")
                self.on_ignorata(text)
                return
        if not rest.strip():
            self.on_fase("ascolto", "Dimmi pure…")
            audio = lis.phrase(wait=6, max_len=12)
            if audio is None:
                self.on_fase("ascolto", "")
                return
            self.on_fase("trascrivo", "Capisco le parole…")
            rest = asm.transcribe(stt, pulisci(audio))
            if not rest or allucinata(rest):
                self.on_fase("ascolto", "")
                return
        self.on_frase(rest)
        lis.flush()

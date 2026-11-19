"""WALL-E Audio Studio - motore audio: caricamento MP3, effetti, esportazione, riproduzione.

Nessuna dipendenza dalla GUI, cosi' si puo' provare da solo.
Le operazioni sono NON distruttive: i file originali non vengono mai toccati,
gli effetti sono "ricette" (dizionari) applicate al volo o esportate in un nuovo MP3.
"""
import copy
import os
import threading
import time
from fractions import Fraction

import numpy as np
import sounddevice as sd
from scipy import signal

SR = 44100

# ---------------------------------------------------------------- ricetta effetti
DEFAULT_FX = {
    "start_s": 0.0,       # taglio inizio (secondi)
    "end_s": 0.0,         # taglio fine: secondi tolti dalla coda
    "gain_db": 0.0,       # volume
    "normalize": False,   # porta il picco a -1 dB
    "fade_in": 0.0,       # secondi
    "fade_out": 0.0,
    "reverse": False,
    "pitch_st": 0.0,      # semitoni (come un nastro: cambia anche la durata)
    "lowpass": 20000.0,   # Hz (20000 = spento)
    "highpass": 20.0,     # Hz (20 = spento)
    "distortion": 0.0,    # 0..1
    "robot": 0.0,         # 0..1 mix modulazione ad anello
    "robot_hz": 70.0,
    "vibrato": 0.0,       # 0..1 profondita'
    "vibrato_hz": 6.0,
    "echo_mix": 0.0,      # 0..1
    "echo_ms": 260.0,
    "echo_fb": 0.40,
    "reverb_mix": 0.0,    # 0..1
    "reverb_time": 1.2,   # secondi
}

PRESETS = {
    "Originale": {},
    "WALL-E robotico": {"robot": 0.35, "robot_hz": 90.0, "highpass": 180.0, "lowpass": 6500.0, "vibrato": 0.15, "vibrato_hz": 7.0},
    "Piccolo e acuto": {"pitch_st": 5.0, "highpass": 250.0},
    "Grave e pesante": {"pitch_st": -5.0, "lowpass": 5000.0, "gain_db": 2.0},
    "Telefono": {"highpass": 500.0, "lowpass": 3200.0, "distortion": 0.25},
    "Eco canyon": {"echo_mix": 0.5, "echo_ms": 380.0, "echo_fb": 0.55},
    "Cattedrale": {"reverb_mix": 0.55, "reverb_time": 2.6},
    "Glitch": {"distortion": 0.5, "robot": 0.6, "robot_hz": 160.0},
    "Tremolante": {"vibrato": 0.6, "vibrato_hz": 9.0},
}


def new_fx(**kw):
    fx = copy.deepcopy(DEFAULT_FX)
    fx.update(kw)
    return fx


def clean_fx(fx):
    """Completa una ricetta con i valori mancanti (compatibilita' con file vecchi)."""
    out = new_fx()
    out.update({k: v for k, v in (fx or {}).items() if k in DEFAULT_FX})
    return out


def fx_summary(fx):
    """Testo breve con gli effetti attivi, es. 'vol +3dB, eco, riverbero'."""
    fx = clean_fx(fx)
    d = DEFAULT_FX
    parts = []
    if abs(fx["gain_db"]) > 0.05:
        parts.append(f"vol {fx['gain_db']:+.0f}dB")
    if fx["start_s"] > 0 or fx["end_s"] > 0:
        parts.append("taglio")
    if abs(fx["pitch_st"]) > 0.05:
        parts.append(f"tono {fx['pitch_st']:+.0f}")
    if fx["reverse"]:
        parts.append("inverso")
    if fx["lowpass"] < 19000 or fx["highpass"] > 25:
        parts.append("filtro")
    if fx["distortion"] > 0.01:
        parts.append("distorsione")
    if fx["robot"] > 0.01:
        parts.append("robot")
    if fx["vibrato"] > 0.01:
        parts.append("vibrato")
    if fx["echo_mix"] > 0.01:
        parts.append("eco")
    if fx["reverb_mix"] > 0.01:
        parts.append("riverbero")
    if fx["fade_in"] > 0 or fx["fade_out"] > 0:
        parts.append("fade")
    if fx["normalize"]:
        parts.append("norm")
    return ", ".join(parts) if parts else "-"


def fx_is_default(fx):
    return clean_fx(fx) == DEFAULT_FX


# ---------------------------------------------------------------- I/O
_cache = {}


def load_audio(path):
    """Decodifica un MP3/WAV/... in float32 stereo a 44.1 kHz, shape (n, 2). Con cache."""
    key = (path, os.path.getmtime(path))
    if key in _cache:
        return _cache[key]
    import av
    container = av.open(path)
    stream = container.streams.audio[0]
    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=SR)
    chunks = []
    for frame in container.decode(stream):
        for f in resampler.resample(frame):
            chunks.append(f.to_ndarray())
    for f in resampler.resample(None):
        chunks.append(f.to_ndarray())
    container.close()
    if not chunks:
        x = np.zeros((SR // 10, 2), dtype=np.float32)
    else:
        x = np.concatenate(chunks, axis=1).T.astype(np.float32)
    if len(_cache) > 60:
        _cache.pop(next(iter(_cache)))
    _cache[key] = x
    return x


def save_mp3(x, path, bitrate=192000):
    """Scrive un array (n,2) float32 in un MP3."""
    import av
    x = np.clip(x, -1.0, 1.0)
    pcm = (x.T * 32767).astype(np.int16)
    container = av.open(path, "w")
    stream = container.add_stream("libmp3lame", rate=SR)
    stream.bit_rate = bitrate
    step = 1152 * 8
    for i in range(0, pcm.shape[1], step):
        block = np.ascontiguousarray(pcm[:, i:i + step])
        frame = av.AudioFrame.from_ndarray(block, format="s16p", layout="stereo")
        frame.sample_rate = SR
        frame.pts = None
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()


def duration_of(path):
    try:
        import av
        with av.open(path) as c:
            if c.duration:
                return c.duration / 1_000_000
    except Exception:
        pass
    return len(load_audio(path)) / SR


# ---------------------------------------------------------------- effetti
def _resample(x, ratio):
    """Cambia la velocita' di riproduzione: ratio > 1 = piu' veloce e piu' acuto."""
    if abs(ratio - 1.0) < 1e-4:
        return x
    fr = Fraction(ratio).limit_denominator(2000)
    up, down = fr.denominator, fr.numerator
    return signal.resample_poly(x, up, down, axis=0).astype(np.float32)


def _butter(x, kind, hz):
    hz = min(max(hz, 20.0), SR / 2 - 200)
    sos = signal.butter(2, hz, btype=kind, fs=SR, output="sos")
    return signal.sosfilt(sos, x, axis=0).astype(np.float32)


def _vibrato(x, depth, rate):
    n = len(x)
    t = np.arange(n) / SR
    max_delay = depth * 0.004 * SR  # fino a 4 ms
    idx = np.arange(n) - max_delay * (1 + np.sin(2 * np.pi * rate * t)) / 2
    idx = np.clip(idx, 0, n - 1)
    out = np.empty_like(x)
    for c in range(x.shape[1]):
        out[:, c] = np.interp(idx, np.arange(n), x[:, c])
    return out


def _echo(x, mix, ms, fb):
    d = max(int(SR * ms / 1000), 1)
    fb = min(max(fb, 0.0), 0.92)
    repeats = 1
    level = 1.0
    while level > 0.02 and repeats < 14:
        level *= fb
        repeats += 1
    wet = np.zeros((len(x) + d * repeats, x.shape[1]), dtype=np.float32)
    level = 1.0
    for r in range(1, repeats):
        level *= fb if r > 1 else 1.0
        o = d * r
        wet[o:o + len(x)] += x * level
    out = np.zeros_like(wet)
    out[:len(x)] = x * (1 - mix * 0.35)
    return out + wet * mix


def _reverb(x, mix, rt):
    rt = max(rt, 0.15)
    n = int(SR * rt)
    rng = np.random.default_rng(7)  # stesso riverbero ogni volta
    t = np.arange(n) / SR
    env = np.exp(-6.9 * t / rt)  # -60 dB dopo rt secondi
    ir = np.stack([rng.standard_normal(n) * env, rng.standard_normal(n) * env], axis=1).astype(np.float32)
    ir /= np.sqrt((ir ** 2).sum(0).max()) + 1e-9
    wet = signal.fftconvolve(x, ir * 1.6, axes=0, mode="full").astype(np.float32)
    dry = np.zeros_like(wet)
    dry[:len(x)] = x
    return dry * (1 - mix * 0.5) + wet * mix


def apply_fx(x, fx):
    """Applica la ricetta a un array (n,2). Ritorna un nuovo array float32."""
    fx = clean_fx(fx)
    x = x.copy()
    n = len(x)
    s = int(fx["start_s"] * SR)
    e = n - int(fx["end_s"] * SR)
    if s > 0 or e < n:
        x = x[min(s, n - 1):max(e, min(s, n - 1) + 256)]
    if len(x) < 64:
        return np.zeros((SR // 20, 2), dtype=np.float32)
    if abs(fx["pitch_st"]) > 0.01:
        x = _resample(x, 2 ** (fx["pitch_st"] / 12.0))
    if fx["reverse"]:
        x = x[::-1].copy()
    if fx["highpass"] > 25:
        x = _butter(x, "highpass", fx["highpass"])
    if fx["lowpass"] < 19000:
        x = _butter(x, "lowpass", fx["lowpass"])
    if fx["distortion"] > 0.01:
        drive = 1 + fx["distortion"] * 14
        x = np.tanh(x * drive) / np.tanh(drive) * (1 - 0.3 * fx["distortion"])
    if fx["robot"] > 0.01:
        t = np.arange(len(x)) / SR
        carrier = np.sin(2 * np.pi * fx["robot_hz"] * t).astype(np.float32)[:, None]
        x = x * (1 - fx["robot"]) + x * carrier * fx["robot"] * 1.4
    if fx["vibrato"] > 0.01:
        x = _vibrato(x, fx["vibrato"], fx["vibrato_hz"])
    if fx["echo_mix"] > 0.01:
        x = _echo(x, fx["echo_mix"], fx["echo_ms"], fx["echo_fb"])
    if fx["reverb_mix"] > 0.01:
        x = _reverb(x, fx["reverb_mix"], fx["reverb_time"])
    n = len(x)
    if fx["fade_in"] > 0:
        k = min(int(fx["fade_in"] * SR), n)
        x[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
    if fx["fade_out"] > 0:
        k = min(int(fx["fade_out"] * SR), n)
        x[n - k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
    if fx["normalize"]:
        peak = float(np.abs(x).max())
        if peak > 1e-4:
            x *= 10 ** (-1 / 20) / peak
    if abs(fx["gain_db"]) > 0.01:
        x *= 10 ** (fx["gain_db"] / 20)
    return np.clip(x, -1.0, 1.0).astype(np.float32)


def peaks(x, width):
    """Picchi min/max per disegnare la forma d'onda: array (width, 2)."""
    mono = x.mean(axis=1) if x.ndim > 1 else x
    n = len(mono)
    if n == 0:
        return np.zeros((width, 2), dtype=np.float32)
    edges = np.linspace(0, n, width + 1).astype(int)
    out = np.zeros((width, 2), dtype=np.float32)
    for i in range(width):
        seg = mono[edges[i]:max(edges[i + 1], edges[i] + 1)]
        out[i] = (seg.min(), seg.max())
    return out


# ---------------------------------------------------------------- uscite audio
def output_devices():
    """Elenco (nome, indice) delle uscite audio, senza doppioni."""
    seen, res = set(), []
    try:
        apis = sd.query_hostapis()
        mme = [i for i, a in enumerate(apis) if a["name"] == "MME"]
        for idx, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0 and (not mme or d["hostapi"] == mme[0]):
                name = d["name"]
                if name not in seen and "Mappatore" not in name and "Driver sonori" not in name:
                    seen.add(name)
                    res.append((name, idx))
    except Exception:
        pass
    return res


def find_device(substr):
    for name, idx in output_devices():
        if substr.lower() in name.lower():
            return idx
    return None


# ---------------------------------------------------------------- player
class Player:
    """Riproduce un array alla volta. Thread-safe, con stop e posizione."""

    def __init__(self):
        self.device = None
        self.volume = 1.0
        self._gen = 0
        self._start = 0.0
        self._len = 0.0
        self._lock = threading.Lock()
        self.label = ""
        self.current = None

    def play(self, x, label=""):
        with self._lock:
            self._gen += 1
            sd.stop()
            self.label = label
            self.current = x
            self._len = len(x) / SR
            self._start = time.monotonic()
            try:
                sd.play(np.clip(x * self.volume, -1, 1), SR, device=self.device)
            except Exception as ex:
                self._len = 0
                raise RuntimeError(f"Uscita audio non disponibile: {ex}")
            return self._gen

    def play_blocking(self, x, label=""):
        gen = self.play(x, label)
        end = self._start + self._len
        while time.monotonic() < end:
            if self._gen != gen:
                return False
            time.sleep(0.01)
        return self._gen == gen

    def stop(self):
        with self._lock:
            self._gen += 1
            self._len = 0
            sd.stop()

    @property
    def generation(self):
        return self._gen

    def position(self):
        """(secondi trascorsi, durata) se sta suonando, altrimenti None."""
        if self._len <= 0:
            return None
        t = time.monotonic() - self._start
        if t >= self._len:
            return None
        return t, self._len


# ---------------------------------------------------------------- unire piu' suoni
def trim_silence(x, rel_db=-42.0, margin_ms=12.0):
    """Toglie il silenzio (o quasi) a inizio e fine, lasciando un piccolo margine."""
    if len(x) < 256:
        return x
    mono = np.abs(x).max(axis=1)
    peak = float(mono.max())
    if peak < 1e-5:
        return x
    win = max(int(SR * 0.004), 1)
    env = np.convolve(mono, np.ones(win) / win, mode="same")
    idx = np.where(env > peak * 10 ** (rel_db / 20))[0]
    if len(idx) == 0:
        return x
    m = int(SR * margin_ms / 1000)
    return x[max(idx[0] - m, 0):min(idx[-1] + m, len(x))]


def active_rms(x):
    """Volume 'percepito' della parte con suono (ignora le code quasi silenziose)."""
    a = np.abs(x).max(axis=1)
    peak = float(a.max()) or 1.0
    sel = x[a > 0.08 * peak]
    return float(np.sqrt((sel ** 2).mean())) if len(sel) else 1e-6


def _best_shift(tail, head, max_shift):
    """Di quanti campioni spostare l'inizio del secondo suono perche' l'onda combaci meglio col finale del primo."""
    L = len(tail)
    a = tail - tail.mean()
    na = np.linalg.norm(a) + 1e-9
    best, bestv = 0, -2.0
    for s in range(0, max_shift + 1, 2):
        seg = head[s:s + L]
        if len(seg) < L:
            break
        seg = seg - seg.mean()
        v = float(np.dot(a, seg) / (na * (np.linalg.norm(seg) + 1e-9)))
        if v > bestv:
            best, bestv = s, v
    return best


def join_clips(pieces, gaps_ms, opts=None):
    """Unisce piu' suoni (array (n,2)) in uno solo.

    gaps_ms[i] = pausa in ms dopo il suono i. Dove la pausa e' 0 e 'continuous' e' attivo,
    i due suoni vengono fusi con una dissolvenza incrociata a potenza costante, dopo aver
    allineato la fase (cerca il punto in cui le due onde combaciano meglio).
    Ritorna (audio, punti_di_giunzione_in_secondi).
    """
    o = {"trim": True, "match": True, "continuous": True, "xfade_ms": 120.0, "normalize": True}
    o.update(opts or {})
    ps = [p.astype(np.float32) for p in pieces if len(p) > 0]
    if not ps:
        return np.zeros((SR // 20, 2), dtype=np.float32), []
    if o["trim"]:
        ps = [trim_silence(p) for p in ps]
    if o["match"] and len(ps) > 1:
        rms = np.array([active_rms(p) for p in ps])
        target = float(np.median(rms))
        ps = [np.clip(p * float(np.clip(target / r, 0.25, 4.0)), -1, 1) for p, r in zip(ps, rms)]
    out = ps[0]
    joints = []
    for i in range(1, len(ps)):
        b = ps[i]
        gap = int(gaps_ms[i - 1]) if i - 1 < len(gaps_ms) else 0
        if gap > 0 or not o["continuous"]:
            sil = np.zeros((int(SR * max(gap, 0) / 1000), 2), dtype=np.float32)
            joints.append(len(out) / SR)
            out = np.concatenate([out, sil, b])
            continue
        L = min(int(SR * o["xfade_ms"] / 1000), len(out) // 2, len(b) // 2)
        if L < 64:
            joints.append(len(out) / SR)
            out = np.concatenate([out, b])
            continue
        S = max(min(int(SR * 0.02), len(b) - L - 1), 0)
        s = _best_shift(out[-L:].mean(axis=1), b[:L + S].mean(axis=1), S)
        bb = b[s:]
        L = min(L, len(bb))
        t = np.linspace(0, np.pi / 2, L, dtype=np.float32)
        mixed = out[-L:] * np.cos(t)[:, None] + bb[:L] * np.sin(t)[:, None]
        joints.append((len(out) - L) / SR)
        out = np.concatenate([out[:-L], mixed, bb[L:]])
    k = min(int(SR * 0.004), len(out) // 4)
    if k > 0:
        out[:k] *= np.linspace(0, 1, k, dtype=np.float32)[:, None]
        out[-k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
    if o["normalize"]:
        pk = float(np.abs(out).max())
        if pk > 1e-4:
            out = out * (10 ** (-1 / 20) / pk)
    return np.clip(out, -1, 1).astype(np.float32), joints

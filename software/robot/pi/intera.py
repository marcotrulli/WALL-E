"""Intera - interazione: occhi DX/SX (separati), display, altoparlante, riflessi ai feedback dei servo.

Ingressi:
  "pc.cmd"    esprimi -> occhi_sx / occhi_dx / suono subito; comportamento -> Loco ("se serve")
              stop    -> ferma suono e Loco, occhi aperti
  "dev.evt"   riflessi IMMEDIATI senza aspettare il PC (config "riflessi"): es. FORZA = qualcuno stringe
              la mano -> occhi sorpresi + verso "Stupito", poi l'evento va comunque al PC (lo manda Rx)
  "stato"     aggiorna il display
Uscite:  "loco.esegui", "loco.stop", "intera.occhi" (per Debug), "pc.out" evento RIFLESSO

Occhi: ogni nome del catalogo ha un disegno (occhi.py: quelli di base + quelli che crei nell'editor dell'app); GestoreOcchi (pi/occhi_driver.py) li anima e li
manda ai display GC9A01. Finche' il display vero non e' acceso in config ("occhi_display": {"driver": "gc9a01"}) si disegna su un simulatore e basta.
Il suono e' vero: sul Pi ffmpeg | aplay verso l'HDMI della TV; sul PC (simulazione) le casse del PC.
"""
import collections
import os
import random
import subprocess
import threading
import time

from common import ON_PI, load_config, make_log, sound_catalog
from pi.bus import BusClient


class Eye:
    def __init__(self, side, log, gestore=None):
        self.side, self.log, self.gestore = side, log, gestore
        self.anim = "aperti"

    def show(self, anim, variabili=None):
        """Mette l'espressione `anim` su questo occhio (sul display, se c'e' un disegno per quel nome)."""
        if anim:
            self.anim = anim
            if self.gestore is not None:
                try:
                    self.gestore.imposta(self.side, anim, variabili)
                except Exception as ex:
                    self.log(f"occhio {self.side}: espressione '{anim}' non disegnata ({ex!r})")
        return self.anim


SR = 48000


def analyze(pcm):
    """PCM s16 stereo 48 kHz (array 'h') -> (durata s, picchi [[min,max]...] per l'onda, inviluppo ogni 20 ms 0-1).
    Solo libreria standard: max/min sulle fette sono veloci anche sul Pi 3A+."""
    n = len(pcm) // 2
    dur = n / SR
    if n < 2:
        return dur, [], []
    bins, peaks = 120, []
    for i in range(bins):
        s = pcm[2 * (i * n // bins):2 * ((i + 1) * n // bins):6] or pcm[0:2]
        peaks.append([round(min(s) / 32768, 3), round(max(s) / 32768, 3)])
    hop, env = SR // 50, []
    for a in range(0, n, hop):
        s = pcm[2 * a:2 * (a + hop):8]
        env.append(max(max(s), -min(s)) if s else 0)
    top = max(env) or 1
    return dur, peaks, [round(e / top, 2) for e in env]


class Player:
    """Suona un mp3 per volta e ne calcola onda e inviluppo (per il display).
    Sul Pi: ffmpeg decodifica -> aplay sull'HDMI della TV. Sul PC (simulazione): casse del PC (sounddevice)."""

    def __init__(self, cfg, log):
        self.log = log
        self.lock = threading.Lock()
        self.gen = 0
        self.aplay = None
        self.cur, self.pos = None, 0
        self._cache = collections.OrderedDict()
        self.mode = os.environ.get("WALLE_AUDIO", "pi" if ON_PI else "pc")
        self.device = cfg.get("audio", {}).get("uscita_pi", "default")
        self.volume = float(cfg.get("audio", {}).get("volume", 0.85))
        if self.mode == "pc":
            try:
                import sounddevice
                self.sd = sounddevice
            except Exception as ex:
                self.log("audio del PC non disponibile, suoni solo scritti:", ex)
                self.mode = "muto"
        if self.mode == "pi":
            self._ensure_pump()                 # flusso HDMI aperto da subito: la TV non si muta

    def decode(self, path):
        """mp3 -> PCM s16 stereo 48 kHz (array 'h')."""
        import array
        out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path, "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"],
                             capture_output=True, timeout=20).stdout
        a = array.array("h")
        a.frombytes(out[:len(out) // 2 * 2])
        if a:                                   # i file sono bassi (picco ~25%): porto il picco a `volume` del massimo
            g = min(6.0, self.volume * 32767 / (max(max(a), -min(a)) or 1))
            a = array.array("h", (int(x * g) for x in a))
        return a

    def decode_pc(self, path):
        import array
        import av                         # gia' installato per Audio Studio
        a = array.array("h")
        with av.open(path) as f:
            res = av.AudioResampler(format="s16", layout="stereo", rate=SR)
            for frame in f.decode(audio=0):
                for fr in res.resample(frame):
                    a.frombytes(bytes(fr.planes[0])[:fr.samples * 4])
        return a

    def prepare(self, path):
        """Decodifica e analizza. Ritorna (pcm, durata, picchi, inviluppo). I suoni gia' usati restano in memoria (su un Pi 3A+
        decodificare un mp3 con ffmpeg e normalizzarlo in Python costa piu' di mezzo secondo: la seconda volta e' istantaneo)."""
        chiave = (path, os.path.getmtime(path), self.volume)
        if chiave in self._cache:
            self._cache.move_to_end(chiave)
            return self._cache[chiave]
        pcm = self.decode(path) if self.mode == "pi" else self.decode_pc(path)
        ris = (pcm,) + analyze(pcm)
        self._cache[chiave] = ris
        while len(self._cache) > 12:
            self._cache.popitem(last=False)
        return ris

    def play_pcm(self, pcm):
        """Suona in un thread; un play o stop successivo interrompe questo."""
        self.stop()
        with self.lock:
            self.gen += 1
        if self.mode == "pi":
            with self.lock:
                self.cur, self.pos = memoryview(pcm.tobytes()), 0
            self._ensure_pump()
        elif self.mode == "pc":
            import numpy as np
            x = np.frombuffer(pcm.tobytes(), dtype=np.int16).reshape(-1, 2)
            self.sd.play(x, SR)

    # La TV muta l'HDMI quando non c'e' audio e ci mette ~1 s a riaccendersi: i versi brevi andrebbero persi.
    # Per questo un solo aplay resta SEMPRE aperto e riceve silenzio finche' non c'e' un suono da suonare.
    def _ensure_pump(self):
        if getattr(self, "_pump_t", None) and self._pump_t.is_alive():
            return
        self._pump_t = threading.Thread(target=self._pump, daemon=True)
        self._pump_t.start()

    def _pump(self):
        chunk = SR // 20 * 4                       # 50 ms
        silence = bytes(chunk)
        guasti = 0                                 # aperture fallite di fila (HDMI staccato o TV spenta): attesa crescente, log rado
        while self.mode == "pi":
            partito = time.monotonic()
            p = subprocess.Popen(["aplay", "-q", "-D", self.device, "--buffer-time=150000", "-f", "S16_LE", "-c", "2",
                                  "-r", str(SR)], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                while True:
                    with self.lock:
                        cur = self.cur
                        if cur is not None and self.pos < len(cur):
                            data = bytes(cur[self.pos:self.pos + chunk])
                            self.pos += chunk
                            data += bytes(chunk - len(data))
                        else:
                            self.cur, data = None, silence
                    p.stdin.write(data)
                    p.stdin.flush()
            except (BrokenPipeError, OSError):
                pass
            try:
                p.kill()
            except OSError:
                pass
            p.wait()                               # niente processi zombie
            guasti = 1 if time.monotonic() - partito > 10 else guasti + 1       # aveva funzionato a lungo: ricomincio da capo
            if guasti == 1 or guasti % 60 == 0:
                self.log("audio: aplay si e' chiuso (HDMI staccato o TV spenta?), lo riapro; suono muto finche' non torna")
            time.sleep(min(1.0 * guasti, 5.0))

    def stop(self):
        with self.lock:
            self.gen += 1
            self.cur = None
        if self.mode == "pc":
            self.sd.stop()


class Intera:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.occhi = None
        try:
            from pi.occhi_driver import GestoreOcchi
            self.occhi = GestoreOcchi(cfg, log)
        except Exception as ex:                          # niente PIL o altro: gli occhi restano solo nomi (come prima), il resto funziona
            log(f"occhi disegnati non disponibili ({ex!r}): solo i nomi")
        self.eyes = {"sx": Eye("sx", log, self.occhi), "dx": Eye("dx", log, self.occhi)}
        self.cat = sound_catalog(cfg)
        self.player = Player(cfg, log)
        self.stato = "standby"
        self.last_reflex = {}
        self._seq = 0
        self.bus = BusClient("intera", ["pc.cmd", "dev.evt", "stato", "occhi.ricarica"], cfg["bus"]["porta"], self.on_bus, log=log)
        log(f"{len(self.cat['suoni'])} suoni in {self.cat['cartella']}, audio: {self.player.mode}"
            + (f", occhi: display {self.occhi.display.nome}" if self.occhi else ""))
        self.set_eyes("aperti", "aperti", "(avvio)")

    def set_eyes(self, sx=None, dx=None, motivo="", variabili=None):
        if sx:
            self.eyes["sx"].show(sx, variabili)
        if dx:
            self.eyes["dx"].show(dx, variabili)
        self.log(f"occhi  SX:{self.eyes['sx'].anim:<12} DX:{self.eyes['dx'].anim:<12} {motivo}")
        self.bus.pub("intera.occhi", {"sx": self.eyes["sx"].anim, "dx": self.eyes["dx"].anim})

    def play(self, sid, motivo="", emozione=None):
        path = os.path.join(self.cat["cartella"], sid.replace("/", os.sep))
        if not os.path.exists(path):
            self.log("suono mancante:", sid)
            return
        self.log(f"suono  {sid} {motivo}")
        self._seq += 1
        seq = self._seq
        if self.player.mode == "muto":
            self.bus.pub("intera.suono", {"id": sid, "emozione": emozione, "durata": 1.0, "picchi": [], "inviluppo": []})
            return

        def run():
            try:
                pcm, dur, peaks, env = self.player.prepare(path)
            except Exception as ex:
                self.log("errore decodifica:", sid, ex)
                return
            if seq != self._seq:                      # nel frattempo e' stato chiesto un altro suono: quello vecchio non parte piu'
                return
            self.player.play_pcm(pcm)
            self.bus.pub("intera.suono", {"id": sid, "emozione": emozione, "durata": round(dur, 2),
                                          "picchi": peaks, "inviluppo": env})
        threading.Thread(target=run, daemon=True).start()

    def on_bus(self, topic, d, da):
        if topic == "occhi.ricarica":                   # il PC ha mandato nuove espressioni (pc_link ha scritto config/occhi.json)
            if self.occhi:
                self.occhi.ricarica()
                self.log("occhi: espressioni ricaricate")
            return
        if topic == "pc.cmd":
            if d.get("cmd") == "esprimi":
                if d.get("occhi_sx") or d.get("occhi_dx"):
                    self.set_eyes(d.get("occhi_sx"), d.get("occhi_dx"), "(dal PC)", d.get("occhi_var"))
                if d.get("suono"):
                    self.play(d["suono"], "(dal PC)", d.get("emozione"))
                comp = d.get("comportamento")
                if comp and comp != "nessuno":
                    self.bus.pub("loco.esegui", {"comportamento": comp, "rif": d.get("id")})
            elif d.get("cmd") == "stop":
                self._seq += 1                            # annulla anche i suoni ancora in decodifica
                self.player.stop()
                self.bus.pub("loco.stop", {"motivo": "stop dal PC"})
                self.set_eyes("aperti", "aperti", "(stop)")
        elif topic == "dev.evt":
            r = self.cfg["riflessi"].get(d.get("evt"))
            if not r:
                return
            key = (d.get("evt"), d.get("id"))
            if time.monotonic() - self.last_reflex.get(key, 0) < 2.0:   # niente raffiche
                return
            self.last_reflex[key] = time.monotonic()
            self.set_eyes(r.get("occhi"), r.get("occhi"), f"(riflesso {d.get('evt')} {d.get('id', '')})")
            clips = self.cat["emozioni"].get(r.get("emozione"), [])
            if clips:
                self.play(random.choice(clips), f"(riflesso {r.get('emozione')})", r.get("emozione"))
            m = self.cfg["motori"].get(d.get("id"), {})
            self.bus.pub("pc.out", {"t": "evt", "evt": "RIFLESSO", "causa": d.get("evt"), "id_motore": d.get("id"),
                                    "parte": f"{m.get('parte', '?')}, {m.get('giunto', '?')}",
                                    "occhi": r.get("occhi"), "emozione": r.get("emozione")})
        elif topic == "stato":
            if d.get("stato") != self.stato:
                self.stato = d.get("stato")
                self.log(f"display: stato = {self.stato}")   # TODO display mini HDMI


def main():
    cfg = load_config()
    Intera(cfg, make_log("intera", "\033[93m"))
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()

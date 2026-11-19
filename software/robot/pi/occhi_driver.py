"""Occhi sul Raspberry: anima le espressioni (occhi.py) e le manda ai due display rotondi GC9A01 240x240.

  GestoreOcchi   tiene l'animazione in corso di ogni occhio (sx, dx indipendenti) e spinge sul display un'immagine nuova solo quando cambia.
  DisplaySimulato  (predefinito) non tocca l'hardware: tiene l'ultima immagine (la guardi con `python -m pi.occhi_driver --guarda`).
  DisplayGC9A01    il driver vero: SPI0 con spidev (CE0 = occhio sinistro = GPIO8, CE1 = destro = GPIO7), DC = GPIO25, RST = GPIO24, BL = GPIO18
                   (schema in WALL-E\\README.txt sez. 3.2). **NON PROVATO sull'hardware**: scritto dalla scheda tecnica, si accende solo con
                   config "occhi_display": {"driver": "gc9a01"} in robot.json (o locale.json). Per provare il cablaggio:
                       python3 -m pi.occhi_driver --prova          (barre di colore, poi i due occhi 'aperti')
  Se l'hardware non risponde, il Pi continua con il simulatore e lo scrive nel log: gli occhi non fermano mai il robot.

Config (tutta facoltativa) in robot.json:
  "occhi_display": {"driver": "simulato", "spi_hz": 24000000, "dc": 25, "rst": 24, "bl": 18, "luminosita": 100, "rotazione": 0,
                    "inverti_sx_dx": false, "supersampling": 2, "bgr": true, "fps_max": 15}
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import occhi as O  # noqa: E402

LATO = O.LATO


class DisplaySimulato:
    nome = "simulato"

    def __init__(self, cfg=None, log=print):
        self.log = log
        self.ultimo = {"sx": None, "dx": None}
        self.conteggio = {"sx": 0, "dx": 0}

    def mostra(self, lato, img):
        self.ultimo[lato] = img
        self.conteggio[lato] += 1

    def spegni(self):
        pass


# comandi del GC9A01 (sequenza di accensione consueta dei moduli rotondi 1.28": Waveshare/Adafruit/LVGL)
_INIT = [
    (0xEF, []), (0xEB, [0x14]), (0xFE, []), (0xEF, []), (0xEB, [0x14]), (0x84, [0x40]), (0x85, [0xFF]), (0x86, [0xFF]), (0x87, [0xFF]), (0x88, [0x0A]),
    (0x89, [0x21]), (0x8A, [0x00]), (0x8B, [0x80]), (0x8C, [0x01]), (0x8D, [0x01]), (0x8E, [0xFF]), (0x8F, [0xFF]), (0xB6, [0x00, 0x20]),
    ("MADCTL", None), (0x3A, [0x05]), (0x90, [0x08, 0x08, 0x08, 0x08]), (0xBD, [0x06]), (0xBC, [0x00]), (0xFF, [0x60, 0x01, 0x04]), (0xC3, [0x13]),
    (0xC4, [0x13]), (0xC9, [0x22]), (0xBE, [0x11]), (0xE1, [0x10, 0x0E]), (0xDF, [0x21, 0x0C, 0x02]), (0xF0, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]),
    (0xF1, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]), (0xF2, [0x45, 0x09, 0x08, 0x08, 0x26, 0x2A]), (0xF3, [0x43, 0x70, 0x72, 0x36, 0x37, 0x6F]),
    (0xED, [0x1B, 0x0B]), (0xAE, [0x77]), (0xCD, [0x63]), (0x70, [0x07, 0x07, 0x04, 0x0E, 0x0F, 0x09, 0x07, 0x08, 0x03]), (0xE8, [0x34]),
    (0x62, [0x18, 0x0D, 0x71, 0xED, 0x70, 0x70, 0x18, 0x0F, 0x71, 0xEF, 0x70, 0x70]), (0x63, [0x18, 0x11, 0x71, 0xF1, 0x70, 0x70, 0x18, 0x13, 0x71, 0xF3, 0x70, 0x70]),
    (0x64, [0x28, 0x29, 0xF1, 0x01, 0xF1, 0x00, 0x07]), (0x66, [0x3C, 0x00, 0xCD, 0x67, 0x45, 0x45, 0x10, 0x00, 0x00, 0x00]),
    (0x67, [0x00, 0x3C, 0x00, 0x00, 0x00, 0x01, 0x54, 0x10, 0x32, 0x98]), (0x74, [0x10, 0x85, 0x80, 0x00, 0x00, 0x4E, 0x00]), (0x98, [0x3E, 0x07]),
    (0x35, []), (0x21, []),
]


class DisplayGC9A01:
    """Driver vero (non provato sull'hardware). Solleva un'eccezione se manca spidev/GPIO o l'SPI: chi lo crea ripiega sul simulatore."""
    nome = "gc9a01"

    def __init__(self, cfg, log=print):
        import spidev
        self.log = log
        c = cfg or {}
        self.pin = {"dc": int(c.get("dc", 25)), "rst": int(c.get("rst", 24)), "bl": int(c.get("bl", 18))}
        self.hz = int(c.get("spi_hz", 24_000_000))
        self.rot = int(c.get("rotazione", 0)) % 360
        self.bgr = bool(c.get("bgr", True))
        self.luce = max(0, min(100, int(c.get("luminosita", 100))))
        self.scambia = bool(c.get("inverti_sx_dx", False))
        self.lock = threading.Lock()
        self._gpio_apri()
        self.spi = {}
        for lato, dev in (("sx", 0), ("dx", 1)):
            s = spidev.SpiDev()
            s.open(0, dev)
            s.max_speed_hz = self.hz
            s.mode = 0
            self.spi[lato] = s
        self._reset()
        for lato in ("sx", "dx"):
            self._inizializza(lato)
        self._luce(self.luce)
        log(f"display GC9A01 pronti (SPI0 CE0=SX CE1=DX, {self.hz / 1e6:.0f} MHz, DC GPIO{self.pin['dc']}, RST GPIO{self.pin['rst']}, BL GPIO{self.pin['bl']})")

    # ---- GPIO: lgpio (Bookworm), altrimenti RPi.GPIO
    def _gpio_apri(self):
        try:
            import lgpio
            self.lg = lgpio
            self.h = lgpio.gpiochip_open(0)
            for k in ("dc", "rst", "bl"):
                lgpio.gpio_claim_output(self.h, self.pin[k], 0)
            self._scrivi_pin = lambda k, v: self.lg.gpio_write(self.h, self.pin[k], 1 if v else 0)
            self._pwm = lambda duty: self.lg.tx_pwm(self.h, self.pin["bl"], 1000, duty)
        except ImportError:
            import RPi.GPIO as G
            self.G = G
            G.setmode(G.BCM)
            G.setwarnings(False)
            for k in ("dc", "rst", "bl"):
                G.setup(self.pin[k], G.OUT, initial=G.LOW)
            self._scrivi_pin = lambda k, v: G.output(self.pin[k], G.HIGH if v else G.LOW)
            self._pwm = lambda duty: self._scrivi_pin("bl", duty >= 50)

    def _luce(self, perc):
        try:
            self._pwm(perc) if perc < 100 else self._scrivi_pin("bl", 1)
        except Exception:
            self._scrivi_pin("bl", perc > 0)

    def _reset(self):
        self._scrivi_pin("rst", 1)
        time.sleep(0.02)
        self._scrivi_pin("rst", 0)
        time.sleep(0.05)
        self._scrivi_pin("rst", 1)
        time.sleep(0.15)

    def _cmd(self, lato, c, dati=()):
        s = self.spi[lato]
        self._scrivi_pin("dc", 0)
        s.writebytes([c])
        if dati:
            self._scrivi_pin("dc", 1)
            s.writebytes(list(dati))

    def _inizializza(self, lato):
        madctl = {0: 0x08, 90: 0x68, 180: 0xC8, 270: 0xA8}.get(self.rot, 0x08)
        if not self.bgr:
            madctl &= ~0x08
        for c, dati in _INIT:
            self._cmd(lato, madctl_cmd(c), [madctl] if c == "MADCTL" else dati)
        self._cmd(lato, 0x11)
        time.sleep(0.12)
        self._cmd(lato, 0x29)
        time.sleep(0.02)

    def mostra(self, lato, img):
        """img: immagine PIL 240x240 (o byte RGB565 gia' pronti)."""
        if self.scambia:
            lato = "dx" if lato == "sx" else "sx"
        dati = img if isinstance(img, (bytes, bytearray)) else O.a_rgb565(img)
        with self.lock:
            self._cmd(lato, 0x2A, [0, 0, 0, LATO - 1])
            self._cmd(lato, 0x2B, [0, 0, 0, LATO - 1])
            self._cmd(lato, 0x2C)
            self._scrivi_pin("dc", 1)
            s = self.spi[lato]
            try:
                s.writebytes2(dati)
            except AttributeError:
                for i in range(0, len(dati), 4096):
                    s.writebytes(list(dati[i:i + 4096]))

    def spegni(self):
        try:
            self._luce(0)
            for s in self.spi.values():
                s.close()
        except Exception:
            pass


def madctl_cmd(c):
    return 0x36 if c == "MADCTL" else c


def crea_display(cfg, log=print):
    """Il display scelto in config; se non parte (nessun SPI, nessun hardware) il simulatore, con una riga nel log."""
    c = (cfg or {}).get("occhi_display", {})
    if str(c.get("driver", "simulato")).lower() == "gc9a01":
        try:
            return DisplayGC9A01(c, log)
        except Exception as ex:
            log(f"occhi: display GC9A01 non disponibili ({ex!r}): uso il simulatore")
    return DisplaySimulato(c, log)


class GestoreOcchi:
    """Anima i due occhi. imposta('sx', 'tristi') parte subito; un'espressione che non e' in loop resta sull'ultimo livello."""

    def __init__(self, cfg, log=print, display=None, percorso=None):
        self.cfg, self.log = cfg, log
        c = cfg.get("occhi_display", {}) if cfg else {}
        self.ss = 1 if int(c.get("supersampling", 2)) <= 1 else 2
        self.fps_max = max(1, min(O.LIM["fps"], int(c.get("fps_max", 15))))          # il Pi 3A+ ha poca CPU: anche se l'espressione chiede 25 fps, si va a questo massimo
        self.percorso = percorso
        self.display = display or crea_display(cfg, log)
        self.lock = threading.RLock()
        self.attivi = {"sx": None, "dx": None}
        self.sveglia = threading.Event()
        self.ricarica()
        threading.Thread(target=self._ciclo, daemon=True).start()

    def ricarica(self):
        """Rilegge config/occhi.json (dopo 'Invia al robot'). Le animazioni in corso continuano con quelle vecchie finche' non ne parte una nuova."""
        with self.lock:
            self.dati = O.carica(self.percorso)
            self.base = O.espressioni_base()

    def esiste(self, nome):
        return self._espressione(nome) is not None

    def _espressione(self, nome):
        with self.lock:
            e = O.trova(nome, self.dati)
            if e is not None and O.valida(e):
                e = None                                   # una disegnata ma rovinata: si prova quella di base con lo stesso nome
            return e or self.base.get(nome)

    def imposta(self, lato, nome, variabili=None):
        """Mette l'espressione `nome` sull'occhio `lato`. True se esiste un disegno per quel nome."""
        e = self._espressione(nome)
        if e is None:
            return False
        with self.lock:
            a = self.attivi.get(lato)
            if a and a["nome"] == nome and not variabili and len(a["an"].liv) <= 1 and a["an"].ripeti != 0:
                return True                                  # e' gia' li' e non si muove: niente da rifare (ne' da rimandare al display)
        try:
            an = O.Animatore(e, lato, variabili, ss=self.ss)
            an.fps = min(an.fps, self.fps_max)
        except Exception as ex:
            self.log(f"occhi: espressione '{nome}' non utilizzabile ({ex!r})")
            return False
        with self.lock:
            self.attivi[lato] = {"an": an, "t0": time.monotonic(), "ultimo": None, "nome": nome}
        self.sveglia.set()
        return True

    def imposta_variabili(self, lato, variabili):
        with self.lock:
            a = self.attivi.get(lato)
            if a:
                a["an"].imposta(variabili)
                a["ultimo"] = None
        self.sveglia.set()

    def ferma(self):
        with self.lock:
            self.attivi = {"sx": None, "dx": None}

    def _ciclo(self):
        while True:
            self.sveglia.wait(timeout=2.0)
            attesa = 0.2
            try:
                with self.lock:
                    lavori = [(l, a) for l, a in self.attivi.items() if a]
                richiede_ancora = False
                for lato, a in lavori:
                    t = (time.monotonic() - a["t0"]) * 1000
                    img = a["an"].immagine(t)
                    if img is not a["ultimo"]:                 # immagini identiche (livelli fermi, passi gia' disegnati) non si rimandano al display
                        self.display.mostra(lato, img)
                        a["ultimo"] = img
                    if not a["an"].finita(t) and a["an"].totale > 0 and (len(a["an"].liv) > 1 or a["an"].ripeti == 0):
                        richiede_ancora = True
                        attesa = min(attesa, 1.0 / max(1, a["an"].fps))
                if not richiede_ancora:
                    self.sveglia.clear()                      # niente da animare: il thread dorme (il Pi 3A+ ha poca CPU)
                    attesa = 0.0
            except Exception as ex:
                if time.time() - getattr(self, "_err_t", 0) > 30:
                    self._err_t = time.time()
                    self.log(f"occhi: errore nel ciclo ({ex!r})")
                attesa = 0.5
            if attesa:
                time.sleep(attesa)


def _prova():
    """python3 -m pi.occhi_driver --prova : barre di colore su entrambi i display, poi 'aperti'."""
    import json
    from common import load_config, make_log
    log = make_log("occhi_prova")
    cfg = load_config()
    cfg.setdefault("occhi_display", {})["driver"] = "gc9a01"
    d = crea_display(cfg, log)
    print("driver:", d.nome)
    from PIL import Image, ImageDraw
    for colore in ("#ff0000", "#00ff00", "#0000ff", "#ffffff"):
        img = Image.new("RGB", (LATO, LATO), colore)
        ImageDraw.Draw(img).ellipse([60, 60, 180, 180], fill="#000000")
        for lato in ("sx", "dx"):
            d.mostra(lato, img)
        time.sleep(1.0)
    g = GestoreOcchi(cfg, log, display=d)
    for nome in ("aperti", "felici", "tristi", "innamorati", "ammicca", "aperti"):
        for lato in ("sx", "dx"):
            g.imposta(lato, nome)
        time.sleep(2.0)
    print("fatto:", json.dumps({"driver": d.nome}))


def _guarda():
    """python -m pi.occhi_driver --guarda : disegna le espressioni di base e di config/occhi.json in PNG (cartella 'anteprima_occhi') per vederle senza display."""
    d = DisplaySimulato()
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "anteprima_occhi")
    os.makedirs(out, exist_ok=True)
    tutte = dict(O.espressioni_base())
    tutte.update({e["nome"]: e for e in O.carica()["espressioni"]})
    for nome, e in tutte.items():
        for lato in ("sx", "dx"):
            img = O.maschera_tonda(O.Animatore(e, lato).immagine(0))
            img.save(os.path.join(out, f"{nome}_{lato}.png"))
    print(f"{len(tutte)} espressioni disegnate in {out}")
    return d


if __name__ == "__main__":
    if "--prova" in sys.argv:
        _prova()
    else:
        _guarda()

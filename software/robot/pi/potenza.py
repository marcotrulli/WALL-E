"""POTENZA: tensione, corrente e potenza del Raspberry (V, A, W) una volta al secondo, sul bus locale ("pi.potenza").

Il Raspberry Pi 3A+ NON ha un sensore di corrente: non puo' misurare quanto consuma. Due modi:

  1. MISURA VERA (consigliata): un sensore INA219 / INA226 (poche euro) in serie all'alimentazione 5 V del Pi, collegato all'I2C
     (SDA = GPIO2 pin 3, SCL = GPIO3 pin 5, VCC 3,3 V, GND). Il programma lo trova da solo (indirizzi 0x40-0x4F) e usa V, A, W veri.
     Resistenza di shunt: `potenza.shunt_ohm` in config/robot.json (0,1 ohm sulle schede Adafruit/comuni INA219; 0,002 sulle INA226 grandi).
  2. STIMA (se il sensore non c'e'): potenza = base + carico CPU + camera + schermo, tarata con 4 numeri in robot.json ("potenza": {...}).
     Serve solo come ordine di grandezza: per tararla confrontala con un misuratore USB e correggi idle_w e core_w.
     La tensione e' 5,0 V nominali; se il Pi segnala SOTTOTENSIONE (sotto circa 4,63 V, e' una misura VERA del Pi) la mostra.
  Il Pi misura per davvero solo: temperatura, frequenza, tensione del nucleo e i flag di sottotensione / throttling.

Il consumo e' quello del solo Raspberry (con la sua camera/schermo): servo, ESP32 e motori hanno alimentazione separata.
Prova da solo sul Pi:   python3 -m pi.potenza
"""
import os
import subprocess
import sys
import time

try:
    from common import load_config, make_log
    from pi.bus import BusClient
except ImportError:                       # prova da solo
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from common import load_config, make_log
    from pi.bus import BusClient

I2C_SLAVE = 0x0703


# ----------------------------------------------------------------------------------------------- sensori INA (I2C, solo libreria standard)
class Ina:
    """INA219 o INA226 sul bus I2C 1."""

    def __init__(self, indirizzo, tipo, shunt_ohm, dev="/dev/i2c-1"):
        import fcntl                        # solo Linux (sul PC, in simulazione, non c'e' e non serve)
        self.tipo, self.shunt = tipo, shunt_ohm
        self.fd = os.open(dev, os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, indirizzo)
        self.indirizzo = indirizzo
        if tipo == "INA226":
            self._scrivi(0x00, 0x4527)            # media su 16 campioni, conversioni 1,1 ms, modo continuo
        else:
            self._scrivi(0x00, 0x399F)            # 32 V, +-320 mV, 12 bit, modo continuo

    def _leggi(self, reg):
        os.write(self.fd, bytes([reg]))
        b = os.read(self.fd, 2)
        return (b[0] << 8) | b[1]

    def _scrivi(self, reg, val):
        os.write(self.fd, bytes([reg, (val >> 8) & 0xFF, val & 0xFF]))

    @staticmethod
    def _con_segno(v):
        return v - 65536 if v & 0x8000 else v

    def misura(self):
        if self.tipo == "INA226":
            volt = self._leggi(0x02) * 1.25e-3
            shunt_v = self._con_segno(self._leggi(0x01)) * 2.5e-6
        else:
            volt = (self._leggi(0x02) >> 3) * 4e-3
            shunt_v = self._con_segno(self._leggi(0x01)) * 10e-6
        amp = shunt_v / self.shunt
        return volt, amp

    def chiudi(self):
        os.close(self.fd)


def trova_ina(shunt_ohm):
    """Cerca un INA219/INA226 ai soliti indirizzi. Ritorna Ina oppure None."""
    if not os.path.exists("/dev/i2c-1"):
        return None
    import fcntl
    for addr in range(0x40, 0x50):
        try:
            fd = os.open("/dev/i2c-1", os.O_RDWR)
            fcntl.ioctl(fd, I2C_SLAVE, addr)
            os.write(fd, bytes([0xFE]))
            b = os.read(fd, 2)
            costruttore = (b[0] << 8) | b[1]
            os.close(fd)
        except OSError:
            try:
                os.close(fd)
            except Exception:
                pass
            continue
        tipo = "INA226" if costruttore == 0x5449 else "INA219"
        try:
            s = Ina(addr, tipo, shunt_ohm)
            v, a = s.misura()
            if 2.0 < v < 30.0:                        # una tensione sensata: e' davvero un INA
                return s
            s.chiudi()
        except OSError:
            continue
    return None


# ----------------------------------------------------------------------------------------------- misure del Pi
def vcgen(*args):
    try:
        return subprocess.run(["vcgencmd", *args], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ""


class Cpu:
    def __init__(self):
        self.prev = self._leggi()

    @staticmethod
    def _leggi():
        try:
            with open("/proc/stat") as f:
                p = f.readline().split()[1:]
            v = list(map(int, p[:8]))
            return sum(v), v[3] + v[4]
        except OSError:
            return 0, 0

    def uso(self):
        """Uso medio della CPU 0..1 dall'ultima chiamata."""
        t, i = self._leggi()
        dt, di = t - self.prev[0], i - self.prev[1]
        self.prev = (t, i)
        return max(0.0, min(1.0, 1 - di / dt)) if dt > 0 else 0.0


def stato_pi():
    out = {}
    s = vcgen("get_throttled")
    try:
        f = int(s.split("=")[1], 16)
    except (IndexError, ValueError):
        f = 0
    out["sottotensione"] = bool(f & 0x1)            # adesso sotto ~4,63 V (misura vera del Pi)
    out["sottotensione_avvenuta"] = bool(f & 0x10000)
    out["throttling"] = bool(f & 0x2 or f & 0x4)
    try:
        out["temp"] = float(vcgen("measure_temp").split("=")[1].split("'")[0])
    except (IndexError, ValueError):
        out["temp"] = None
    try:
        out["mhz"] = round(int(vcgen("measure_clock", "arm").split("=")[1]) / 1e6)
    except (IndexError, ValueError):
        out["mhz"] = None
    try:
        out["v_core"] = float(vcgen("measure_volts", "core").split("=")[1].rstrip("V"))
    except (IndexError, ValueError):
        out["v_core"] = None
    return out


STIMA_DEFAULT = {"idle_w": 1.15, "core_w": 0.5, "camera_w": 0.35, "schermo_w": 0.25, "v_nominale": 5.0}
# valori INDICATIVI per un Pi 3A+: da tarare con un misuratore USB (vedi intestazione)


class Potenza:
    def __init__(self, cfg, log, bus=None):
        self.cfg, self.log, self.bus = cfg, log, bus
        c = cfg.get("potenza", {})
        self.stima_cfg = dict(STIMA_DEFAULT, **c.get("stima", {}))
        self.shunt = c.get("shunt_ohm", 0.1)
        self.camera_attiva = bool(cfg.get("camera", {}).get("attiva"))
        self.ina = trova_ina(self.shunt)
        self.cpu = Cpu()
        self.log(f"potenza: {'sensore ' + self.ina.tipo + ' a 0x%02x (misura vera)' % self.ina.indirizzo if self.ina else 'nessun sensore INA: STIMA'}")

    def campione(self):
        st = stato_pi()
        uso = self.cpu.uso()
        s = self.stima_cfg
        if self.ina:
            try:
                v, a = self.ina.misura()
                fonte = self.ina.tipo
                w = v * a
            except OSError:
                self.ina = None
                v = a = w = None
                fonte = "errore"
        else:
            v = a = w = None
            fonte = "stima"
        if w is None:
            w = s["idle_w"] + s["core_w"] * 4 * uso + (s["camera_w"] if self.camera_attiva else 0) + s["schermo_w"]
            v = s["v_nominale"] if not st["sottotensione"] else 4.6
            a = w / v
            fonte = "stima"
        return dict(st, V=round(v, 2), A=round(a, 3), W=round(w, 2), fonte=fonte, cpu=round(uso * 100))

    def loop(self, periodo=1.0):
        while True:
            d = self.campione()
            if self.bus:
                self.bus.pub("pi.potenza", d)
            time.sleep(periodo)


def main():
    cfg = load_config()
    log = make_log("potenza", "\033[36m")
    if "--stampa" in sys.argv or sys.stdout.isatty():
        p = Potenza(cfg, print)
        while True:
            d = p.campione()
            print(f"{time.strftime('%H:%M:%S')}  {d['V']:.2f} V  {d['A']:.3f} A  {d['W']:.2f} W  ({d['fonte']})  CPU {d['cpu']}%  "
                  f"{d['temp']}C {d['mhz']} MHz" + ("  SOTTOTENSIONE!" if d["sottotensione"] else ""))
            time.sleep(1.0)
    bus = BusClient("potenza", [], cfg["bus"]["porta"], lambda *a: None, log=log)
    Potenza(cfg, log, bus).loop()


if __name__ == "__main__":
    main()

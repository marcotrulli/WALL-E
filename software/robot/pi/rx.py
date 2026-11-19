"""Rx - smista il flusso di informazioni: cosa arriva, dove va, a chi.

Ingressi:
  bus "dev.rx"   righe GREZZE dei dispositivi (Loco possiede le porte seriali e gliele gira senza leggerle)
  bus "stato", "loco.stato"   per il riassunto al PC
Uscite:
  "dev.ack"  ACK/ERR -> Loco            "dev.evt"  eventi -> Intera, Loco, State Manager, Debug
  "tel"      telemetria/stati -> Debug, Intera (Feetech ridotti a 2 Hz sul bus)
  "pc.out"   eventi importanti -> PC      "pc.tel"  riassunto ~5 Hz -> PC (src "m" misurato / "e" stimato)
  "debug.sfs" righe scartate

SFS (Safe Fallback Security): una riga con checksum sbagliato, formato rotto o ID che non appartiene a quel
dispositivo viene SCARTATA e segnalata, non arriva a nessuno. Vale per TUTTI i dispositivi (anche il PC,
vedi pc_link.validate). Ospita anche il collegamento col PC (pc_link), finche' config "pc.ospite" e' "rx".
"""
import threading
import time

from common import load_config, make_log, motors_of
from pi.bus import BusClient
import walle_proto as P

PC_EVENTS = {"LIMITE", "TEMP_ALTA", "NON_RISPONDE", "FORZA", "WATCHDOG", "DISPOSITIVO_MUTO", "DISPOSITIVO_OK"}


class Rx:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.ids_of = {g: set(motors_of(cfg, gruppo=g)) for g in cfg["dispositivi"]}
        self.motors = cfg["motori"]
        self.tel = {}                       # id -> ultimo stato noto
        self.tel_lock = threading.Lock()
        self._last_bus_tel = {}
        self.dev_hb = {}
        self.dev_mute = set()
        self.stato = "standby"
        self.comportamento = ""
        self.potenza, self._potenza_t = {}, 0.0
        self.discarded = 0
        self.bus = BusClient("rx", ["dev.rx", "stato", "loco.stato", "pc.perso", "pi.potenza"], cfg["bus"]["porta"], self.on_bus, log=log)
        threading.Thread(target=self._pc_tel_loop, daemon=True).start()
        threading.Thread(target=self._dev_watch, daemon=True).start()

    # ---------------------------------------------------------------- bus
    def on_bus(self, topic, d, da):
        if topic == "dev.rx":
            self.on_dev_line(d.get("dev", "?"), d.get("riga", ""))
        elif topic == "pi.potenza":
            self.potenza, self._potenza_t = d, time.monotonic()   # V, A, W del Raspberry (misura vera o stima) -> riassunto al PC
        elif topic == "stato":
            self.stato = d.get("stato", self.stato)
        elif topic == "loco.stato":
            c = d.get("comportamento", "") if d.get("fase") == "inizio" else ""
            self.comportamento = "movimento diretto" if c.startswith("__") else c      # __muovi / __gira: nomi interni
        elif topic == "pc.perso":
            self.bus.pub("loco.stop", {"motivo": "PC sparito"})

    def sfs(self, dev, raw, why):
        self.discarded += 1
        self.log(f"SFS: scartata da {dev} ({why}): {raw}")
        self.bus.pub("debug.sfs", {"dev": dev, "riga": raw, "motivo": why})

    def on_dev_line(self, dev, raw):
        try:
            ln = P.decode(raw)
        except P.ProtoError as ex:
            return self.sfs(dev, raw, str(ex))
        mid = ln.head if ln.kind == "ID" else ln.get("ID")
        if mid is not None and mid not in self.ids_of.get(dev, ()):
            return self.sfs(dev, raw, f"ID {mid} non appartiene a {dev}")

        if ln.kind == "HB":
            self.dev_hb[dev] = time.monotonic()
            if dev in self.dev_mute:
                self.dev_mute.discard(dev)
                self._event(dev, "DISPOSITIVO_OK", {"dev": dev})
            return
        if ln.kind in ("ACK", "ERR"):
            reason = ln.extra()[0][0] if ln.kind == "ERR" and ln.extra() else ""
            self.bus.pub("dev.ack", {"dev": dev, "q": ln.head, "ok": ln.kind == "ACK", "motivo": reason})
            if ln.kind == "ERR":
                self.log(f"{dev} ha rifiutato Q:{ln.head} ({reason})")
                self.bus.pub("pc.out", {"t": "evt", "evt": "COMANDO_RIFIUTATO", "dev": dev, "motivo": reason})
            return
        if ln.kind == "ID":
            self.on_status(dev, mid, ln)
            return
        if ln.kind == "EVT":
            fields = {k.lower(): (ln.num(k) if ln.num(k) is not None else v) for k, v in ln.extra()}
            self._event(dev, ln.head, fields)

    def on_status(self, dev, mid, ln):
        m = self.motors[mid]
        entry = {"src": "m" if m["tipo"] == "feetech" else "e", "t": time.time()}
        for k, v in ln.extra():
            n = ln.num(k)
            entry[k.lower()] = n if n is not None else v
        with self.tel_lock:
            prev = self.tel.get(mid, {})
            merged = dict(prev)
            merged.update(entry)
            self.tel[mid] = merged
        # sul bus: subito se cambia lo stato, altrimenti al massimo 2 volte al secondo
        now = time.monotonic()
        if prev.get("status") != merged.get("status") or now - self._last_bus_tel.get(mid, 0) > 0.5:
            self._last_bus_tel[mid] = now
            self.bus.pub("tel", {"id": mid, "dev": dev, **merged})

    def _event(self, dev, name, fields):
        d = {"dev": dev, "evt": name, **fields}
        self.bus.pub("dev.evt", d)
        if name in PC_EVENTS:
            self.log("evento:", name, fields)
            out = {"t": "evt", "evt": name, "dev": dev}
            for k, v in fields.items():
                out["id_motore" if k == "id" else k] = v
            if name == "LIMITE":
                out["richiesto"], out["applicato"] = out.pop("rich", None), out.pop("appl", None)
            m = self.motors.get(out.get("id_motore"))
            if m:                                          # per l'LLM: "braccio_dx, spalla" dice piu' di "smart_servo_4"
                out["parte"] = f"{m['parte']}, {m['giunto']}"
            self.bus.pub("pc.out", out)

    # ---------------------------------------------------------------- dispositivi muti
    def _dev_watch(self):
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            for dev, dc in self.cfg["dispositivi"].items():
                last = self.dev_hb.get(dev)
                if last and now - last > dc.get("hb_timeout_s", 3.0) and dev not in self.dev_mute:
                    self.dev_mute.add(dev)
                    self.log(f"{dev} non manda piu' heartbeat")
                    self._event(dev, "DISPOSITIVO_MUTO", {"dev": dev})

    # ---------------------------------------------------------------- riassunto per il PC
    def summary(self):
        out = {}
        with self.tel_lock:
            for mid, e in self.tel.items():
                s = {"pos": e.get("pos"), "stato": e.get("status"), "src": e["src"]}
                if e["src"] == "m":
                    s["temp"] = e.get("temp")
                    s["coppia"] = e.get("torque")
                out[mid] = s
        return {"stato": self.stato, "comportamento": self.comportamento,
                "dispositivi": {d: ("muto" if d in self.dev_mute else ("ok" if d in self.dev_hb else "mai visto"))
                                for d in self.cfg["dispositivi"]},
                "dati": out, "pi": self.potenza if time.monotonic() - self._potenza_t < 5.0 else {}}   # niente dati vecchi se il campionatore e' fermo

    def _pc_tel_loop(self):
        period = 1.0 / max(0.5, self.cfg["pc"].get("tel_hz", 5))
        while True:
            time.sleep(period)
            self.bus.pub("pc.tel", self.summary())


def main():
    cfg = load_config()
    log = make_log("rx", "\033[32m")
    Rx(cfg, log)
    if cfg["pc"].get("ospite", "rx") == "rx":
        from pi.pc_link import PcLink
        PcLink(cfg, make_log("pc_link", "\033[35m"))
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()

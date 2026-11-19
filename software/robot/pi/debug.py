"""Debug - stato e "health check" di tutti i processi e dispositivi; monitor degli errori.

Ascolta TUTTO il bus ("*"). Tiene:
  - ultimo segno di vita di ogni sottoprogramma (bus "salute") e di ogni dispositivo (righe HB)
  - contatori: righe scartate dall'SFS (e da chi), comandi rifiutati, eventi per tipo
  - un file di log con tutti i messaggi (la telemetria Feetech solo 1 volta al secondo)
Ogni 5 s scrive una riga di salute. Se il PC chiede "salute" risponde con il rapporto completo.
"""
import collections
import json
import os
import time

from common import ROOT, load_config, make_log
from pi.bus import BusClient

NL = chr(10)
MAX_LOG = 4 * 1024 * 1024


class Debug:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.seen = {}
        self.dev_seen = {}
        self.sfs = collections.Counter()
        self.refused = 0
        self.events = collections.Counter()
        self.stato = "?"
        self.loco = ""
        self.last_tel_log = {}
        os.makedirs(os.path.join(ROOT, "log"), exist_ok=True)
        self.path = os.path.join(ROOT, "log", "debug.log")
        self.file = open(self.path, "a", encoding="utf-8", buffering=1)
        self.scritti = os.path.getsize(self.path)
        self.file.write(f"{NL}===== avvio {time.strftime('%Y-%m-%d %H:%M:%S')} ====={NL}")
        self.bus = BusClient("debug", ["*"], cfg["bus"]["porta"], self.on_bus, log=log)

    def on_bus(self, topic, d, da):
        now = time.monotonic()
        if topic == "salute":
            self.seen[d.get("nome", da)] = now
            return
        if topic == "dev.rx":
            line = d.get("riga", "")
            if line.startswith("HB:"):
                self.dev_seen[d.get("dev")] = now
                return
            if line.startswith("ID:smart_servo"):
                mid = line.split(",", 1)[0]
                if now - self.last_tel_log.get(mid, 0) < 1.0:
                    return
                self.last_tel_log[mid] = now
        elif topic == "debug.sfs":
            self.sfs[d.get("dev", "?")] += 1
        elif topic == "dev.ack" and not d.get("ok"):
            self.refused += 1
        elif topic == "dev.evt":
            self.events[d.get("evt", "?")] += 1
        elif topic == "stato":
            self.stato = d.get("stato", self.stato)
        elif topic == "loco.stato":
            self.loco = d.get("comportamento", "") if d.get("fase") == "inizio" else ""
        elif topic == "pc.cmd" and d.get("cmd") == "salute":
            self.bus.pub("pc.out", {"t": "evt", "evt": "SALUTE", **self.report()})
        elif topic in ("tel", "pc.tel", "intera.suono") or (topic == "pc.cmd" and d.get("cmd") in ("mic", "guida")):
            return                                   # troppo frequenti o gia' coperti dalle righe grezze
        riga = f"{time.strftime('%H:%M:%S')} {da:>13} {topic:<12} {json.dumps(d, ensure_ascii=False)}{NL}"
        self.file.write(riga)
        self.scritti += len(riga)
        if self.scritti > MAX_LOG:                    # il log arrivava a 34 MB in un giorno (scheda SD!): ne tengo due pezzi da 4 MB
            self.file.close()
            try:
                os.replace(self.path, self.path + ".1")
            except OSError:
                pass
            self.file = open(self.path, "a", encoding="utf-8", buffering=1)
            self.scritti = 0

    def report(self):
        now = time.monotonic()
        procs = {p: ("ok" if now - self.seen[p] < 3 else f"muto da {now - self.seen[p]:.0f}s") for p in self.seen}
        devs = {d: ("ok" if now - t < 3 else f"muto da {now - t:.0f}s") for d, t in self.dev_seen.items()}
        return {"processi": procs, "dispositivi": devs, "scartate_sfs": dict(self.sfs),
                "comandi_rifiutati": self.refused, "eventi": dict(self.events), "stato": self.stato}

    def loop(self):
        n, ultimo = 0, None
        while True:
            time.sleep(5)
            n += 1
            r = self.report()
            bad = [k for k, v in {**r["processi"], **r["dispositivi"]}.items() if v != "ok"]
            sfs = sum(self.sfs.values())
            chiave = (self.stato, self.loco, tuple(bad), sfs, self.refused)
            if n > 12 and chiave == ultimo and n % 12:      # dopo il primo minuto: una riga ogni minuto, subito se cambia qualcosa
                continue
            ultimo = chiave
            self.log(f"salute: stato={self.stato} comport.={self.loco or '-'} "
                     f"processi={len(r['processi'])} disp={list(r['dispositivi'])} "
                     f"SFS={sfs} rifiutati={self.refused}" + (f"  !! problemi: {bad}" if bad else ""))


def main():
    cfg = load_config()
    Debug(cfg, make_log("debug", "\033[90m")).loop()


if __name__ == "__main__":
    main()

"""State Manager - decide lo STATO del robot (fermo, standby, movimento, pensando, curiosando, esplorando...).

Ingressi:  "pc.cmd" (esprimi.stato scelto dall'LLM), "loco.stato" (si muove coi cingoli?),
           "pc.perso" / "pc.collegato"
Uscita:    "stato" {stato, motivo}  -> Rx, Intera, Loco, Debug   (al cambio e ogni 2 s)
           "pc.out" evento STATO al cambio

Regole:
  - lo stato scelto dal PC vale finche' il PC non ne sceglie un altro
  - mentre i cingoli girano lo stato e' "movimento", poi torna quello scelto dal PC
  - PC sparito -> "standby";  PC tornato -> "fermo"
"""
import threading
import time

from common import load_config, make_log
from pi.bus import BusClient


class StateManager:
    def __init__(self, cfg, log):
        self.cfg, self.log = cfg, log
        self.stato = "standby"
        self.scelto = "standby"          # ultimo stato voluto dal PC
        self.moving = False
        self.mission = None
        self.bus = BusClient("state_manager", ["pc.cmd", "loco.stato", "loco.stop", "pc.perso", "pc.collegato"],
                             cfg["bus"]["porta"], self.on_bus, log=log)
        threading.Thread(target=self._repeat, daemon=True).start()
        self.publish("avvio")

    def set(self, nuovo, motivo):
        if nuovo not in self.cfg["stati"]:
            return
        if nuovo != self.stato:
            self.log(f"stato: {self.stato} -> {nuovo} ({motivo})")
            self.stato = nuovo
            self.publish(motivo)
            self.bus.pub("pc.out", {"t": "evt", "evt": "STATO", "stato": nuovo, "motivo": motivo})

    def publish(self, motivo=""):
        self.bus.pub("stato", {"stato": self.stato, "motivo": motivo})

    def on_bus(self, topic, d, da):
        if topic == "pc.cmd" and d.get("cmd") == "esprimi" and d.get("stato"):
            self.scelto = d["stato"]
            if not self.moving:
                self.set(self.scelto, "scelto dal PC")
        elif topic == "pc.cmd" and d.get("cmd") == "stop":
            self.mission = None
            self.scelto = "fermo"
            self.set("fermo", "stop")
        elif topic == "pc.cmd" and d.get("cmd") == "missione":
            if d.get("attiva"):
                self.mission = d.get("nome", "")
                stato = {"esplora": "esplorando", "cerca": "curiosando", "segui": "movimento"}.get(self.mission, "esplorando")
                self.set(stato, f"missione {self.mission}")
            else:
                self.mission = None
                self.set(self.scelto, "missione finita")
        elif topic == "loco.stato" and d.get("comportamento") == "guida":
            pass                                         # la guida del pilota non cambia lo stato (lo decide la missione)
        elif topic == "loco.stato" and d.get("locomozione") and not self.mission:
            if d.get("fase") == "inizio":
                self.moving = True
                self.set("movimento", f"cingoli: {d.get('comportamento')}")
            else:
                self.moving = False
                self.set(self.scelto, f"fine {d.get('comportamento')}")
        elif topic == "loco.stato" and d.get("locomozione") and d.get("fase") != "inizio":
            self.moving = False         # fine di un movimento ARRIVATA durante una missione: senza questo restava "in movimento" per sempre
        elif topic == "loco.stop" and (self.moving or self.mission):
            self.mission = None     # Loco fermato (o caduto) a meta' di un movimento
            self.moving = False
            self.set(self.scelto, f"stop: {d.get('motivo', '')}")
        elif topic == "pc.perso":
            self.mission = None
            self.scelto = "standby"
            self.set("standby", "PC sparito")
        elif topic == "pc.collegato":
            self.scelto = "fermo"
            self.set("fermo", "PC collegato")

    def _repeat(self):
        while True:
            time.sleep(2.0)
            self.publish()


def main():
    cfg = load_config()
    StateManager(cfg, make_log("state", "\033[95m"))
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()

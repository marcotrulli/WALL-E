#!/usr/bin/env python3
"""ESP32 SIMULATO: fa finta di avere i 7 Feetech C018 (smart_servo_1..7) e i 6 MG90S (servo_1..servo_6).

Parla col Raspberry ESATTAMENTE come fara' il firmware vero (righe KEY:VAL*CS, vedi walle_proto.py):
  comandi    CMD:MOVE, CMD:MOVEG, CMD:TORQUE, CMD:LIMIT, CMD:STOP   -> ACK:q / ERR:q,MOTIVO
  telemetria Feetech ~10 Hz:  ID:smart_servo_3,POS:43,VEL:58,V:11.93,I:2.1,TEMP:40,TORQUE:10,STATUS:OK
  stato MG90S al cambio:      ID:servo_2,POS:30,STATUS:MOVIMENTO / ARRIVATO
  eventi     EVT:ARRIVATO, EVT:LIMITE, EVT:TEMP_ALTA, EVT:NON_RISPONDE, EVT:FORZA, EVT:WATCHDOG
  heartbeat  HB:n  ogni secondo; se il Pi tace > 1,5 s -> STOP da solo

Dalla console puoi simulare guai:  forza smart_servo_5 | caldo smart_servo_2 | muto smart_servo_3 | ok <id>
Uso:  python sim/esp32_sim.py [--porta 7001]
"""
import argparse
import random
import time

from base import P, SimDevice

FORCE_LOAD = 75          # % di carico quando "qualcuno stringe la mano"
FORCE_THRESHOLD = 55     # sopra questo carico, a servo fermo, e' un FORZA


class Servo:
    def __init__(self, mid, m):
        self.id, self.tipo = mid, m["tipo"]
        self.feetech = self.tipo == "feetech"
        self.pos = float(m.get("riposo", 0))
        self.target = self.pos
        self.speed = 0.0
        self.vel_meas = 0.0
        self.torque = True
        self.temp = 31.0
        self.load = 5.0
        self.volt = 12.0 if self.feetech else 5.0
        self.current = 0.18
        self.lim = {"min": m.get("min", -180), "max": m.get("max", 180),
                    "temp": m.get("temp_max", 70), "i": m.get("corrente_max", 2.5)}
        self.q = None             # Q del movimento in corso (per EVT:ARRIVATO)
        self.moving = False
        self.settle_until = 0.0   # MG90S: ARRIVATO dopo il tempo previsto + assestamento
        self.status = "OK"
        self.mute = False
        self.missed = 0
        self.force_until = 0.0
        self.force_sent = False
        self.hot = False


class Esp32Sim(SimDevice):
    NAME = "esp32"
    COLOR = "\033[36m"

    def __init__(self, port):
        super().__init__(port)
        from common import motors_of
        self.servos = {mid: Servo(mid, m) for mid, m in motors_of(self.cfg, gruppo="esp32").items()}
        self._tel_acc = 0.0

    # ---------------------------------------------------------------- comandi
    def _start_move(self, s, target, speed, q):
        tgt = max(s.lim["min"], min(s.lim["max"], target))
        if tgt != target:                                  # ultima barriera: taglio e avviso
            self.send(P.evt("LIMITE", ID=s.id, RICH=target, APPL=tgt))
        s.target, s.speed, s.q = float(tgt), max(1.0, speed), q
        s.moving = True
        if not s.feetech:
            dur = abs(s.target - s.pos) / s.speed
            s.settle_until = time.monotonic() + dur + 0.15
            s.status = "MOVIMENTO"
            self.send(P.status(s.id, POS=round(s.target), STATUS="MOVIMENTO"))

    def handle_cmd(self, line, q):
        c = line.head
        if c == "MOVE":
            s = self.servos.get(line.get("ID"))
            if not s:
                return P.err(q, "ID_SCONOSCIUTO")
            pos, vel = line.num("POS"), line.num("VEL", 50)
            if pos is None:
                return P.err(q, "MANCA_POS")
            if not s.torque or s.mute:
                return P.err(q, "COPPIA_OFF")
            vmax = self.cfg["motori"][s.id]["vel_max"]
            self._start_move(s, pos, vmax * max(1, min(100, vel)) / 100.0, q)
            return P.ack(q)

        if c == "MOVEG":
            dur = (line.num("TIME") or 0) / 1000.0
            targets = [(k, v) for k, v in line.pairs[2:] if k != "TIME"]
            if dur <= 0 or not targets:
                return P.err(q, "MOVEG_MALFORMATO")
            for k, v in targets:                            # SFS: se un solo ID e' sbagliato non muovo niente
                if k not in self.servos:
                    return P.err(q, "ID_SCONOSCIUTO")
                try:
                    float(v)
                except (TypeError, ValueError):
                    return P.err(q, "VALORE_NON_VALIDO")
            off = [k for k, _ in targets if not self.servos[k].torque or self.servos[k].mute]
            if off:
                return P.err(q, "COPPIA_OFF")
            for k, v in targets:                            # velocita' calcolate per arrivare tutti insieme
                s = self.servos[k]
                vmax = self.cfg["motori"][k]["vel_max"]
                self._start_move(s, float(v), min(vmax, abs(float(v) - s.pos) / dur), q)
            return P.ack(q)

        if c == "TORQUE":
            s = self.servos.get(line.get("ID"))
            if not s:
                return P.err(q, "ID_SCONOSCIUTO")
            s.torque = line.get("ON") == "1"
            if not s.torque:
                s.target, s.moving = s.pos, False
            return P.ack(q)

        if c == "LIMIT":
            s = self.servos.get(line.get("ID"))
            if not s:
                return P.err(q, "ID_SCONOSCIUTO")
            for key, name in (("MIN", "min"), ("MAX", "max"), ("TEMP", "temp"), ("I", "i")):
                if line.num(key) is not None:
                    s.lim[name] = line.num(key)
            return P.ack(q)

        if c == "STOP":
            self.stop_all("STOP")
            return P.ack(q)

        return P.err(q, "CMD_SCONOSCIUTO")

    def stop_all(self, reason):
        for s in self.servos.values():
            was = s.moving
            s.target, s.moving, s.speed = s.pos, False, 0.0
            if was and not s.feetech:                     # gli MG90S non hanno telemetria: dico dove sono rimasti
                s.status = "FERMO"
                self.send(P.status(s.id, POS=round(s.pos), STATUS="FERMO"))

    # ---------------------------------------------------------------- fisica (50 Hz)
    def tick(self, dt):
        now = time.monotonic()
        for s in self.servos.values():
            if s.mute:                                     # il servo non risponde piu'
                s.missed += 1
                if s.missed == 3:
                    s.torque, s.moving, s.status = False, False, "NON_RISPONDE"
                    self.send(P.evt("NON_RISPONDE", ID=s.id))
                continue
            old = s.pos
            if s.torque and s.moving:
                step = s.speed * dt
                d = s.target - s.pos
                s.pos = s.target if abs(d) <= step else s.pos + step * (1 if d > 0 else -1)
            s.vel_meas = abs(s.pos - old) / dt if dt > 0 else 0.0
            forced = now < s.force_until
            s.load = 6 + (28 if s.vel_meas > 1 else 0) + (FORCE_LOAD if forced else 0) + random.uniform(-2, 2)
            s.current = 0.18 + max(0.0, s.load) / 100 * 2.4
            goal = 31 + s.load * 0.35 + (45 if s.hot else 0)
            s.temp += (goal - s.temp) * min(1.0, dt * (0.6 if s.hot else 0.05))

            if s.feetech:
                if s.torque and s.temp > s.lim["temp"] and s.status != "TEMP_ALTA":
                    s.torque, s.moving, s.status = False, False, "TEMP_ALTA"
                    s.target = s.pos
                    self.send(P.evt("TEMP_ALTA", ID=s.id, VAL=round(s.temp)))
                if forced and not s.moving and s.load > FORCE_THRESHOLD and not s.force_sent:
                    s.force_sent = True                     # feedback di forza (Fd.C)
                    self.send(P.evt("FORZA", ID=s.id, VAL=round(s.load * 30 / 100, 1)))
                if not forced:
                    s.force_sent = False
                if s.moving and abs(s.pos - s.target) < 0.05:
                    s.moving = False
                    self.send(P.evt("ARRIVATO", Q=s.q, ID=s.id))
            else:
                if s.moving and s.pos == s.target and now >= s.settle_until:
                    s.moving, s.status = False, "ARRIVATO"
                    self.send(P.status(s.id, POS=round(s.pos), STATUS="ARRIVATO"))
                    self.send(P.evt("ARRIVATO", Q=s.q, ID=s.id))

        self._tel_acc += dt
        if self._tel_acc >= 0.1:                           # telemetria Feetech ~10 Hz
            self._tel_acc = 0.0
            for s in self.servos.values():
                if s.feetech and not s.mute:
                    self.send(P.status(s.id, POS=round(s.pos, 1), VEL=round(s.vel_meas), V=round(s.volt - s.current * 0.05, 2),
                                       I=round(s.current, 2), TEMP=round(s.temp), TORQUE=round(max(0, s.load) * 30 / 100, 1),
                                       STATUS=s.status))

    # ---------------------------------------------------------------- console
    def help_text(self):
        return "forza <id> [s] | caldo <id> | muto <id> | ok <id>"

    def console(self, w):
        if w[0] in ("forza", "caldo", "muto", "ok") and len(w) > 1:
            s = self.servos.get(w[1])
            if not s:
                self.log("ID sconosciuto:", w[1])
                return True
            if w[0] == "forza":
                s.force_until = time.monotonic() + (float(w[2]) if len(w) > 2 else 1.5)
                self.log(f"qualcuno stringe {s.id}")
            elif w[0] == "caldo":
                s.hot = True
                self.log(f"{s.id} si scalda...")
            elif w[0] == "muto":
                s.mute, s.missed = True, 0
                self.log(f"{s.id} non risponde piu'")
            else:
                s.mute = s.hot = False
                s.missed, s.temp, s.torque, s.status = 0, 35.0, True, "OK"
                self.log(f"{s.id} di nuovo a posto")
            return True
        return False

    def status_text(self):
        rows = [f"{'ID':15} {'POS':>7} {'BERS':>7} {'TEMP':>5} {'CARICO':>6}  STATO"]
        for s in self.servos.values():
            rows.append(f"{s.id:15} {s.pos:7.1f} {s.target:7.1f} {s.temp:5.0f} {s.load:6.0f}  "
                        f"{s.status}{'' if s.torque else ' (coppia off)'}{' MUTO' if s.mute else ''}")
        rows.append(f"righe scartate: {self.discarded}")
        return "\n".join(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--porta", type=int, default=7001)
    ap.add_argument("--rete", action="store_true", help="accetta il Raspberry dalla rete locale")
    ap.add_argument("--collega", default=None, help="IP del Raspberry: il simulatore si collega lui al Pi")
    Esp32Sim(ap.parse_args().porta).run()

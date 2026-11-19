#!/usr/bin/env python3
"""SCHEDA STAMPANTE 3D SIMULATA (GT2560 col firmware nuovo): 4 NEMA 17 con driver A4988.

  braccio_stepper_destro, braccio_stepper_sinistro  bracci, asse X avanti/indietro (mm dallo zero del finecorsa)
              CMD:HOME,Q:61,ID:braccio_stepper_sinistro         azzeramento (obbligatorio all'accensione: prima e' NON_AZZERATO)
              CMD:MOVE,Q:60,ID:braccio_stepper_sinistro,POS:40,VEL:50
  cingolo_destro, cingolo_sinistro  cingoli
              CMD:RUN,Q:70,ID:cingolo_sinistro,DIR:AVANTI,VEL:50   vale ~500 ms: il Pi lo deve rinnovare (VEL:0 = ferma)
              CMD:TURN,Q:72,DIR:DX,DEG:20,VEL:50       curva calcolata dalla scheda -> EVT:FINITO,Q:72
  CMD:STOP    ferma tutto (pin EN alto: motori senza corrente)

Le posizioni sono STIMATE (passi contati), niente telemetria periodica: solo righe quando cambia lo stato.
Tiene anche una stima di dove si trova il robot (x, y, direzione) per vedere i movimenti.
Uso:  python sim/scheda_sim.py [--porta 7002]
"""
import argparse
import math
import time

from base import P, SimDevice

TRACK_SPEED_MM_S = 150.0      # velocita' di un cingolo a VEL:100 (solo per la stima della posizione)


class Axis:
    def __init__(self, mid, m):
        self.id = mid
        self.lim = (m.get("min", 0), m.get("max", 120))
        self.vmax = m.get("vel_max", 40)
        self.pos, self.target, self.speed = 0.0, 0.0, 0.0
        self.homed = False
        self.state = "NON_AZZERATO"
        self.q = None
        self.homing_until = 0.0


class Track:
    def __init__(self, mid):
        self.id = mid
        self.dir = 0            # +1 avanti, -1 indietro
        self.vel = 0
        self.expires = 0.0
        self.state = "FERMO"


class SchedaSim(SimDevice):
    NAME = "scheda"
    COLOR = "\033[33m"

    def __init__(self, port):
        super().__init__(port)
        from common import motors_of
        self.axes = {mid: Axis(mid, m) for mid, m in motors_of(self.cfg, tipo="stepper_asse").items()}
        self.tracks = {mid: Track(mid) for mid in motors_of(self.cfg, tipo="cingolo")}
        c = self.cfg.get("cingoli", {})
        self.deg_s = c.get("gradi_al_secondo_a_vel_100", 90)
        self.run_ms = c.get("run_scadenza_ms", 500)
        self.turn = None        # (q, fine, dir)
        self.x = self.y = 0.0
        self.heading = 0.0      # gradi, 0 = davanti all'avvio, positivo = sinistra

    def _set_track(self, t, d, vel, state):
        t.dir, t.vel = d, vel
        if t.state != state:
            t.state = state
            self.send(P.status(t.id, STATUS=state))

    def handle_cmd(self, line, q):
        c = line.head
        mid = line.get("ID")
        if c == "HOME":
            a = self.axes.get(mid)
            if not a:
                return P.err(q, "ID_SCONOSCIUTO")
            a.state, a.homing_until, a.q = "AZZERAMENTO", time.monotonic() + 1.5, q
            self.send(P.status(a.id, STATUS="AZZERAMENTO"))
            return P.ack(q)
        if c == "MOVE":
            a = self.axes.get(mid)
            if not a:
                return P.err(q, "ID_SCONOSCIUTO")
            if not a.homed:
                return P.err(q, "NON_AZZERATO")
            pos = line.num("POS")
            if pos is None:
                return P.err(q, "MANCA_POS")
            tgt = max(a.lim[0], min(a.lim[1], pos))
            if tgt != pos:
                self.send(P.evt("LIMITE", ID=a.id, RICH=pos, APPL=tgt))
            a.target, a.q = float(tgt), q
            a.speed = max(1.0, a.vmax * max(1, min(100, line.num("VEL", 50))) / 100.0)
            a.state = "MOVIMENTO"
            self.send(P.status(a.id, POS=round(a.target), STATUS="MOVIMENTO"))
            return P.ack(q)
        if c == "RUN":
            t = self.tracks.get(mid)
            if not t:
                return P.err(q, "ID_SCONOSCIUTO")
            d = {"AVANTI": 1, "INDIETRO": -1}.get(line.get("DIR"))
            vel = line.num("VEL", 0)
            if d is None:
                return P.err(q, "DIR_NON_VALIDA")
            self.turn = None
            if vel <= 0:
                self._set_track(t, 0, 0, "FERMO")
            else:
                t.expires = time.monotonic() + self.run_ms / 1000.0
                self._set_track(t, d, min(100, vel), line.get("DIR"))
            return P.ack(q)
        if c == "TURN":
            d = line.get("DIR")
            deg, vel = line.num("DEG"), line.num("VEL", 50)
            if d not in ("DX", "SX") or not deg or deg <= 0:
                return P.err(q, "TURN_MALFORMATO")
            vel = max(1, min(100, vel))
            dur = deg / (self.deg_s * vel / 100.0)       # tempo = angolo / velocita' di rotazione calibrata
            self.turn = (q, time.monotonic() + dur, d)
            sx, dx = self.tracks.get("cingolo_sinistro"), self.tracks.get("cingolo_destro")
            if d == "DX":
                self._set_track(sx, 1, vel, "AVANTI")
                self._set_track(dx, -1, vel, "INDIETRO")
            else:
                self._set_track(sx, -1, vel, "INDIETRO")
                self._set_track(dx, 1, vel, "AVANTI")
            return P.ack(q)
        if c == "STOP":
            self.stop_all("STOP")
            return P.ack(q)
        return P.err(q, "CMD_SCONOSCIUTO")

    def stop_all(self, reason):
        self.turn = None
        for t in self.tracks.values():
            self._set_track(t, 0, 0, "FERMO")
        for a in self.axes.values():
            if a.state in ("MOVIMENTO", "AZZERAMENTO"):
                a.target = a.pos
                a.state = "FERMO" if a.homed else "NON_AZZERATO"
                self.send(P.status(a.id, POS=round(a.pos), STATUS=a.state))

    def tick(self, dt):
        now = time.monotonic()
        for a in self.axes.values():
            if a.state == "AZZERAMENTO" and now >= a.homing_until:
                a.pos = a.target = 0.0
                a.homed, a.state = True, "ARRIVATO"
                self.send(P.status(a.id, POS=0, STATUS="AZZERATO"))
                self.send(P.evt("ARRIVATO", Q=a.q, ID=a.id))
            elif a.state == "MOVIMENTO":
                step, d = a.speed * dt, a.target - a.pos
                a.pos = a.target if abs(d) <= step else a.pos + step * (1 if d > 0 else -1)
                if a.pos == a.target:
                    a.state = "ARRIVATO"
                    self.send(P.status(a.id, POS=round(a.pos), STATUS="ARRIVATO"))
                    self.send(P.evt("ARRIVATO", Q=a.q, ID=a.id))
        if self.turn:
            q, end, _ = self.turn
            if now >= end:
                self.turn = None
                for t in self.tracks.values():
                    self._set_track(t, 0, 0, "FERMO")
                self.send(P.evt("FINITO", Q=q))
        else:
            for t in self.tracks.values():                # RUN non rinnovato -> si ferma da solo
                if t.dir and now >= t.expires:
                    self._set_track(t, 0, 0, "FERMO")
        # stima della posizione del robot (cingoli in anello aperto: approssimata)
        sx, dx = self.tracks.get("cingolo_sinistro"), self.tracks.get("cingolo_destro")
        if sx and dx:
            vl = sx.dir * sx.vel / 100 * TRACK_SPEED_MM_S
            vr = dx.dir * dx.vel / 100 * TRACK_SPEED_MM_S
            if self.turn:
                sign = -1 if self.turn[2] == "DX" else 1
                self.heading += sign * self.deg_s * (sx.vel / 100) * dt
            else:
                v = (vl + vr) / 2
                self.x += v * math.cos(math.radians(self.heading)) * dt
                self.y += v * math.sin(math.radians(self.heading)) * dt

    def status_text(self):
        rows = [f"{a.id}: {a.pos:6.1f} mm -> {a.target:6.1f}  {a.state}" for a in self.axes.values()]
        rows += [f"{t.id}: {t.state} vel {t.vel}" for t in self.tracks.values()]
        rows.append(f"robot stimato: x={self.x:.0f} mm  y={self.y:.0f} mm  direzione={self.heading:.0f} gradi")
        rows.append(f"righe scartate: {self.discarded}")
        return "\n".join(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--porta", type=int, default=7002)
    ap.add_argument("--rete", action="store_true", help="accetta il Raspberry dalla rete locale")
    ap.add_argument("--collega", default=None, help="IP del Raspberry: il simulatore si collega lui al Pi")
    SchedaSim(ap.parse_args().porta).run()

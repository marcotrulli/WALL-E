"""Prova di robustezza del programma del Pi, tutto sul PC (simulatori + `python -m pi.main --senza-gui` gia' avviati: vedi avvia_simulazione_locale.bat).
Controlla: valori NaN rifiutati, STOP che annulla i lavori in coda, thread di Loco che sopravvive a un guaio imprevisto, cingoli, curve, telemetria.
    python bench\\prova_pi_locale.py
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc.robot_client import RobotClient  # noqa: E402
from pi.bus import BusClient  # noqa: E402
import walle_proto as P  # noqa: E402
import ws  # noqa: E402

cfg = json.load(open(os.path.join(os.path.dirname(HERE), "config", "robot.json"), encoding="utf-8"))
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


r = RobotClient("ws://127.0.0.1:8765/", cfg["pc"]["chiave"], log=lambda *a: None)
cat = r.connect()
time.sleep(2.5)
pos = lambda mid: (r.tel.get("dati", {}).get(mid) or {}).get("pos")
stato = lambda mid: (r.tel.get("dati", {}).get(mid) or {}).get("stato")

# ------------------------------------------------------------------ NaN / Infinity
c = ws.connect("ws://127.0.0.1:8765/")
c.send(P.jdump(P.envelope("hello", chiave=cfg["pc"]["chiave"])))
c.recv()
c.send('{"v":1,"t":"cmd","ts":1,"id":999,"cmd":"muovi","pose":{"smart_servo_1":NaN},"tempo_ms":500}')
c.settimeout(3)
risposte = []
t0 = time.time()
while time.time() - t0 < 2.5:
    m = c.recv()
    if m is None:
        break
    d = json.loads(m)
    if d.get("t") in ("evt", "ack"):
        risposte.append(d)
        if d.get("evt") == "ERRORE_PROTOCOLLO" or d.get("t") == "ack":
            break
c.close()
verifica("NaN nel JSON: rifiutato (ERRORE_PROTOCOLLO) e il motore NON si muove", any(x.get("evt") == "ERRORE_PROTOCOLLO" for x in risposte) and pos("smart_servo_1") in (0, None),
         (risposte[:2], pos("smart_servo_1")))
ok, err = r.muovi({"smart_servo_1": 1e999}, 500)
verifica("Infinity (1e999) nella posizione: rifiutato", not ok, (ok, err))
ok, err = r.muovi({"smart_servo_1": True}, 500)
verifica("booleano al posto del numero: rifiutato", not ok, (ok, err))
ok, err = r.cingolo("cingolo_destro", 30, 99999)
verifica("durata cingolo fuori limite (99999 ms): rifiutata", not ok, (ok, err))

# ------------------------------------------------------------------ movimenti normali
ok, err = r.muovi({"smart_servo_1": 40}, 600)
time.sleep(1.5)
verifica("muovi: il motore arriva a 40", ok and abs((pos("smart_servo_1") or 0) - 40) < 2, (ok, err, pos("smart_servo_1")))
r.gira("DX", 30, 40)
time.sleep(0.8)
verifica("gira: i cingoli vanno in senso opposto", stato("cingolo_sinistro") == "AVANTI" and stato("cingolo_destro") == "INDIETRO", (stato("cingolo_sinistro"), stato("cingolo_destro")))
r.stop()
time.sleep(1.2)
verifica("STOP: cingoli fermi", stato("cingolo_destro") == "FERMO" and stato("cingolo_sinistro") == "FERMO", (stato("cingolo_destro"), stato("cingolo_sinistro")))
r.cingoli({"cingolo_destro": 40, "cingolo_sinistro": -40}, 1500)
time.sleep(0.7)
verifica("cingoli insieme (uno indietro)", stato("cingolo_destro") == "AVANTI" and stato("cingolo_sinistro") == "INDIETRO", (stato("cingolo_destro"), stato("cingolo_sinistro")))
time.sleep(1.5)
verifica("e dopo il tempo si fermano da soli", stato("cingolo_destro") == "FERMO", stato("cingolo_destro"))

# ------------------------------------------------------------------ STOP vince: un lavoro richiesto subito prima dello STOP non parte
r.muovi({"smart_servo_1": 0}, 400)
time.sleep(1.0)
r.muovi({"smart_servo_1": -60}, 3000)               # lungo
r.stop()
time.sleep(2.0)
verifica("STOP durante un movimento lungo: il motore non arriva a -60", (pos("smart_servo_1") or 0) > -50, pos("smart_servo_1"))

# ------------------------------------------------------------------ guaio imprevisto: Loco continua a rispondere
bus = BusClient("prova", [], cfg["bus"]["porta"], None, print, heartbeat=False)
bus.pub("pc.cmd", {"cmd": "muovi", "pose": {"smart_servo_1": "abc"}, "tempo_ms": 500})      # salta la validazione del Pi (e' diretta sul bus)
time.sleep(1.5)
ok, err = r.muovi({"smart_servo_2": 15}, 500)
time.sleep(1.5)
verifica("dopo un valore assurdo sul bus Loco e' ancora vivo e obbedisce (prima il thread moriva)", ok and abs((pos("smart_servo_2") or 0) - 15) < 2, (ok, err, pos("smart_servo_2")))
r.esprimi(comportamento="riposo")
time.sleep(2)

# ------------------------------------------------------------------ telemetria e consumo
tel = r.tel
verifica("telemetria con dispositivi ok", tel.get("dispositivi", {}).get("esp32") == "ok" and tel.get("dispositivi", {}).get("scheda") == "ok", tel.get("dispositivi"))
verifica("consumo del Pi presente (campionatore di potenza attivo)", (tel.get("pi") or {}).get("W") is not None, tel.get("pi"))
verifica("il nome interno dei movimenti diretti non arriva al PC (__muovi)", not str(tel.get("comportamento", "")).startswith("__"), tel.get("comportamento"))
r.close()
print(f"\n{'TUTTO OK' if not ko else str(ko) + ' ERRORI'}")
sys.exit(1 if ko else 0)

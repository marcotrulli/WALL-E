#!/usr/bin/env python3
"""CONSUMO DEL RASPBERRY in diretta: tensione (V), corrente (A) e potenza (W), una riga al secondo. Ctrl+C = riepilogo.

    python potenza_pi.py                    # si collega al Pi (192.168.1.188)
    python potenza_pi.py --pi ws://wall-e.local:8765/ --minuti 5

Misura VERA solo se sul Pi c'e' un sensore INA219/INA226 sull'I2C (vedi pi/potenza.py): il Pi 3A+ non ha un sensore interno.
Senza sensore e' una STIMA (CPU + camera + schermo) tarabile in config/robot.json -> "potenza" -> "stima": confrontala con un
misuratore USB e correggi idle_w e core_w. Il Pi segnala per davvero la SOTTOTENSIONE (alimentatore debole o cavo troppo lungo).
I dati vanno anche in D:\\WALL-E\\dati\\monitor\\potenza-*.csv. Nell'app (walle_pc.py) lo stesso dato e' in alto a destra.
"""
import argparse
import csv
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from common import PI_IP, cartella_dati  # noqa: E402
from pc.robot_client import RobotClient  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def main():
    cfg = json.load(open(os.path.join(HERE, "config", "robot.json"), encoding="utf-8"))
    ap = argparse.ArgumentParser()
    ap.add_argument("--pi", default=f"ws://{PI_IP}:8765/")
    ap.add_argument("--minuti", type=float, default=0)
    a = ap.parse_args()
    r = RobotClient(a.pi, cfg["pc"]["chiave"], log=lambda *x: None)
    for _ in range(30):
        try:
            r.connect(timeout=3)
            break
        except OSError:
            print("aspetto il Raspberry...")
            time.sleep(1)
    else:
        sys.exit("Raspberry non raggiungibile")
    base = cartella_dati("dati", "monitor")
    os.makedirs(base, exist_ok=True)
    f = open(os.path.join(base, time.strftime("potenza-%Y%m%d-%H%M%S.csv")), "w", newline="", encoding="utf-8")
    w = csv.writer(f)
    w.writerow(["ora", "V", "A", "W", "fonte", "cpu_%", "temp_C", "MHz", "sottotensione", "stato"])
    vals, t0, ult = [], time.time(), None
    print("Consumo del Raspberry (Ctrl+C per il riepilogo)\n")
    try:
        while not a.minuti or time.time() - t0 < a.minuti * 60:
            time.sleep(1.0)
            p = (r.tel or {}).get("pi") or {}
            if not p.get("W") or p is ult:
                continue
            ult = p
            vals.append(p)
            stato = (r.tel or {}).get("stato", "")
            w.writerow([time.strftime("%H:%M:%S"), p["V"], p["A"], p["W"], p["fonte"], p.get("cpu"), p.get("temp"), p.get("mhz"),
                        int(bool(p.get("sottotensione"))), stato])
            f.flush()
            print(f"{time.strftime('%H:%M:%S')}  {p['V']:5.2f} V  {p['A']:6.3f} A  {p['W']:5.2f} W  ({p['fonte']})  CPU {p.get('cpu', 0):3d}%  "
                  f"{p.get('temp')} C  {p.get('mhz')} MHz  [{stato}]" + ("   ⚠ SOTTOTENSIONE" if p.get("sottotensione") else ""))
    except KeyboardInterrupt:
        pass
    f.close()
    if vals:
        ws = [v["W"] for v in vals]
        print(f"\n== RIEPILOGO ({len(vals)} campioni, fonte: {vals[-1]['fonte']}) ==\n"
              f"potenza: minima {min(ws):.2f} W, media {sum(ws) / len(ws):.2f} W, massima {max(ws):.2f} W\n"
              f"corrente: massima {max(v['A'] for v in vals):.3f} A | tensione minima {min(v['V'] for v in vals):.2f} V")
        if any(v.get("sottotensione") for v in vals):
            print("ATTENZIONE: il Raspberry ha segnalato SOTTOTENSIONE: usa un alimentatore migliore (5 V, almeno 2,5 A) o un cavo piu' corto/spesso.")
        if vals[-1]["fonte"] == "stima":
            print("(valori STIMATI: per la misura vera serve un sensore INA219/INA226 sull'I2C del Pi; vedi pi/potenza.py)")


if __name__ == "__main__":
    main()

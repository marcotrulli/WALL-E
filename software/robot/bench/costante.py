#!/usr/bin/env python3
"""Misura quanto e' COSTANTE il carico della GPU con la percezione di WALL-E, con e senza riempimento.

Per ogni configurazione: percezione completa (analisi) a 12 fps su un fotogramma finto + potenza GPU a 10 Hz.
Indici: deviazione standard e escursione della potenza (piu' bassi = piu' costante), tempo per fotogramma, fps.
Uso:  python bench\\costante.py [--secondi 25]
"""
import argparse
import os
import subprocess
import sys
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from pc.carico_costante import CaricoCostante  # noqa: E402
from pc.percezione import Percezione  # noqa: E402


def potenza(secondi, out):
    p = subprocess.Popen(["nvidia-smi", "--query-gpu=power.draw,utilization.gpu", "--format=csv,noheader,nounits", "-lms", "100"],
                         stdout=subprocess.PIPE, text=True)
    t0 = time.time()
    for line in p.stdout:
        try:
            w, u = (float(x) for x in line.split(","))
        except ValueError:
            continue
        out.append((w, u))
        if time.time() - t0 > secondi:
            break
    p.kill()


def prova(perc, img, fill, fps, secondi):
    if fill:
        fill.start()
        time.sleep(1.5)
    dati, ms = [], []
    th = threading.Thread(target=potenza, args=(secondi, dati))
    th.start()
    t_fine = time.time() + secondi
    per = 1.0 / fps if fps else 0
    while time.time() < t_fine:
        t0 = time.perf_counter()
        if fill:
            with fill.priorita():
                perc.analyze(img)
        else:
            perc.analyze(img)
        dt = time.perf_counter() - t0
        ms.append(dt * 1000)
        if per:
            time.sleep(max(0.0, per - dt))
    th.join()
    if fill:
        fill.stop()
    w = np.array([d[0] for d in dati[5:]])
    return {"W_media": w.mean(), "W_dev": w.std(), "W_min": w.min(), "W_max": w.max(),
            "ms": float(np.mean(ms)), "fps": len(ms) / secondi, "n": len(w)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secondi", type=int, default=25)
    a = ap.parse_args()
    perc = Percezione(profondita="fusione", max_fps=0)
    rng = np.random.default_rng(1)
    import cv2
    img = cv2.resize((rng.random((12, 16, 3)) * 255).astype("uint8"), (640, 480), interpolation=cv2.INTER_CUBIC)
    for _ in range(10):
        perc.analyze(img)                                     # riscaldamento
    conf = [("senza riempimento, 12 fps (com'e' ora)", None, 12),
            ("riempimento 0.0 (128), 12 fps", 0.0, 12),
            ("riempimento 0.15 (~230), 12 fps", 0.15, 12), ("riempimento 0.3 (~500), 12 fps", 0.3, 12),
            ("riempimento 0.45 (~900), 12 fps", 0.45, 12)]
    print(f"{'configurazione':42} {'W medi':>7} {'dev W':>6} {'min-max W':>10} {'ms/fot':>7} {'fps':>5}")
    for nome, liv, fps in conf:
        fill = CaricoCostante(perc.torch, perc.device, liv) if liv is not None else None
        r = prova(perc, img, fill, fps, a.secondi)
        print(f"{nome:42} {r['W_media']:7.1f} {r['W_dev']:6.1f} {r['W_min']:4.0f}-{r['W_max']:<5.0f} {r['ms']:7.1f} {r['fps']:5.1f}")


if __name__ == "__main__":
    main()

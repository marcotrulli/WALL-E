#!/usr/bin/env python3
"""PROVA DEL METRO: confronta la distanza stimata dai modelli di profondita' con quella MISURATA col metro.

Metti un oggetto grande e piatto (scatolone, anta) di fronte alla camera, misura con il metro la distanza dalla lente alla sua faccia e
lancia (usa pochi fotogrammi della camera del Pi, o una cartella di jpg):
  python bench/prova_metro.py --reale 2.0 [--pi 192.168.1.188] [--frames CARTELLA]
Ripeti a 1, 2, 3 m. Per ogni modello stampa la mediana della distanza nella zona centrale (40% centrale) e l'errore percentuale.
"""
import argparse
import glob
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
CONFIG = ["fusione", "metric-small", "metric-base", "metric-large", "yolo-n", "yolo-s"]


def prendi(pi, n=5):
    import cv2
    import numpy as np
    r = urllib.request.urlopen(f"http://{pi}:8080/stream", timeout=8)
    buf, out = b"", []
    while len(out) < n:
        buf += r.read1(65536)
        s = buf.find(b"\xff\xd8")
        e = buf.find(b"\xff\xd9", s + 2) if s >= 0 else -1
        if s >= 0 and e >= 0:
            out.append(cv2.imdecode(np.frombuffer(buf[s:e + 2], np.uint8), cv2.IMREAD_COLOR))
            buf = buf[e + 2:]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reale", type=float, required=True, help="distanza misurata col metro, in metri")
    ap.add_argument("--pi", default=__import__("common").PI_IP)
    ap.add_argument("--frames", default="")
    a = ap.parse_args()
    import cv2
    import numpy as np
    from pc.percezione import Percezione
    imgs = [cv2.imread(f) for f in sorted(glob.glob(os.path.join(a.frames, "*.jpg")))[:5]] if a.frames else prendi(a.pi)
    print(f"{len(imgs)} fotogrammi, distanza reale {a.reale} m")
    for cfg in CONFIG:
        try:
            P = Percezione(profondita=cfg, carico_costante=-1)
            vals = []
            for im in imgs:
                d = P.depth_map(im)
                h, w = d.shape
                vals.append(float(np.median(d[int(h * .3):int(h * .7), int(w * .3):int(w * .7)])))
            v = float(np.median(vals))
            print(f"{cfg:14s} {v:6.2f} m   errore {100 * (v - a.reale) / a.reale:+6.1f}%")
            del P
        except Exception as ex:
            print(f"{cfg:14s} errore: {ex!r}"[:150])
        import torch
        torch.cuda.empty_cache()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""BENCHMARK della percezione veloce (YOLO26n + profondita') sul video vero della camera del Pi.

Per ogni configurazione (in un processo separato, per misurare la VRAM pulita):
  - fps dal vivo sullo stream MJPEG (al massimo quelli della camera, 15)
  - fps massimi possibili (stesso fotogramma ripetuto: capacita' di calcolo)
  - millisecondi YOLO e profondita' (media e 95 percentile), VRAM usata
  - un'immagine con riquadri + mappa di profondita' + settori, per controllare a occhio
Rapporti e immagini in D:\\WALL-E\\bench\\rapporti.

Uso:  python bench/bench_visione.py [--config yolo-n,yolo-s,da2-small] [--secondi 20] [--pi 192.168.1.188]
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from common import cartella_dati  # noqa: E402
OUT = cartella_dati("bench", "rapporti")


def vram_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


def draw(img, sc, path):
    import cv2
    import numpy as np
    vis = img.copy()
    H, W = vis.shape[:2]
    for o in sc["oggetti"]:
        x0, y0, x1, y1 = [int(v * s) for v, s in zip(o["box"], (W, H, W, H))]
        cv2.rectangle(vis, (x0, y0), (x1, y1), (0, 200, 255), 2)
        cv2.putText(vis, f"{o['classe']} {o['conf']:.2f} {o.get('dist', '')}", (x0, max(12, y0 - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1)
    cv2.line(vis, (0, int(H * 0.45)), (W, int(H * 0.45)), (255, 255, 255), 1)
    for i, s in enumerate(("sinistra", "centro", "destra")):
        v = sc["settori"].get(s)
        col = (0, 0, 255) if v is not None and v < sc["soglia"] else (0, 220, 0)
        cv2.putText(vis, f"{s}: {v}", (i * W // 3 + 6, H - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
    cv2.putText(vis, f"libera: {sc['direzione_libera']}  vicino: {sc['ostacolo_vicino']}", (6, 20),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    d = sc["profondita"]
    if d is not None:
        dn = (255 * (1 - (d - d.min()) / max(1e-6, d.max() - d.min()))).astype("uint8")   # chiaro = vicino
        dm = cv2.resize(cv2.applyColorMap(dn, cv2.COLORMAP_INFERNO), (W, H), interpolation=cv2.INTER_NEAREST)
        vis = np.hstack([vis, dm])
    cv2.imwrite(path, vis)


def child(cfg, secs, pi, stamp):
    import cv2
    import numpy as np
    import torch
    from pc.percezione import MjpegReader, Percezione
    base = vram_mb()
    t0 = time.time()
    P = Percezione(profondita=cfg)
    load_s = time.time() - t0
    rd = MjpegReader(f"http://{pi}:8080/stream")
    for _ in range(100):
        if rd.jpg:
            break
        time.sleep(0.1)
    img = cv2.imdecode(np.frombuffer(rd.jpg, np.uint8), cv2.IMREAD_COLOR)
    for _ in range(10):                                   # riscaldamento
        P.analyze(img)
    # capacita' massima: stesso fotogramma
    n, t = 0, time.perf_counter()
    while time.perf_counter() - t < 5:
        P.analyze(img)
        n += 1
    fps_max = n / (time.perf_counter() - t)
    # dal vivo
    import threading
    stop = threading.Event()
    scenes = []
    th = threading.Thread(target=P.run, args=(rd, scenes.append, stop), daemon=True)
    th.start()
    time.sleep(secs)
    stop.set()
    th.join(2)
    vram = vram_mb() - base
    ms_y = [s["ms"]["yolo"] for s in scenes]
    ms_d = [s["ms"]["prof"] for s in scenes]
    live_fps = len(scenes) / secs
    frame = cv2.imdecode(np.frombuffer(rd.jpg, np.uint8), cv2.IMREAD_COLOR)
    sc = P.analyze(frame)
    draw(frame, sc, os.path.join(OUT, f"visione-{stamp}-{cfg}.jpg"))
    rd.stop()
    p95 = lambda xs: round(float(np.percentile(xs, 95)), 1) if xs else None   # noqa: E731
    res = {"config": cfg, "caricamento_s": round(load_s, 1), "vram_mb": vram,
           "torch_riservata_mb": round(torch.cuda.max_memory_reserved() / 2**20) if torch.cuda.is_available() else 0,
           "fps_max": round(fps_max, 1), "fps_dal_vivo": round(live_fps, 1),
           "yolo_ms": round(float(np.mean(ms_y)), 1) if ms_y else None, "yolo_ms_p95": p95(ms_y),
           "prof_ms": round(float(np.mean(ms_d)), 1) if ms_d else None, "prof_ms_p95": p95(ms_d),
           "esempio": {k: sc[k] for k in ("oggetti", "persone", "settori", "ostacolo_vicino", "direzione_libera")},
           "riassunto_llm": P.summary_text(sc)}
    print("RISULTATO " + json.dumps(res, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="yolo-n,yolo-s,da2-small")
    ap.add_argument("--secondi", type=int, default=20)
    ap.add_argument("--pi", default=__import__("common").PI_IP)
    ap.add_argument("--figlio", default=None)
    ap.add_argument("--stamp", default=time.strftime("%Y%m%d-%H%M"))
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    os.makedirs(OUT, exist_ok=True)
    if args.figlio:
        return child(args.figlio, args.secondi, args.pi, args.stamp)
    results = []
    for cfg in args.config.split(","):
        print(f"===== {cfg}")
        p = subprocess.run([sys.executable, os.path.abspath(__file__), "--figlio", cfg, "--secondi", str(args.secondi),
                            "--pi", args.pi, "--stamp", args.stamp], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"), cwd=os.path.dirname(HERE))
        line = next((l for l in p.stdout.splitlines() if l.startswith("RISULTATO ")), None)
        if not line:
            print("   errore:", (p.stdout + p.stderr)[-800:])
            continue
        r = json.loads(line[10:])
        results.append(r)
        print(f"   VRAM {r['vram_mb']} MB · fps max {r['fps_max']} · dal vivo {r['fps_dal_vivo']} · "
              f"YOLO {r['yolo_ms']} ms (p95 {r['yolo_ms_p95']}) · profondita' {r['prof_ms']} ms (p95 {r['prof_ms_p95']})")
        print("   " + r["riassunto_llm"])
        time.sleep(3)
    with open(os.path.join(OUT, f"visione-{args.stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()

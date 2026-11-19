#!/usr/bin/env python3
"""CONFRONTO DEI MODELLI di visione su fotogrammi veri (cartella di jpg, di solito dalla camera del Pi).

Misura, per ogni modello: tempo per fotogramma (medio e p95), picco di VRAM, e per i rilevatori anche la STABILITA'
(su una scena ferma gli oggetti non dovrebbero comparire/sparire: ogni variazione e' un errore) e quanti riquadri
fuori dall'elenco "atteso" escono (falsi positivi). Per la profondita': rumore nel tempo e accordo tra modelli.
Non serve la verita' a mano per i rilevatori: si passa --atteso "bottle,cup" (classi che CI SONO davvero nella scena);
tutto il resto con confidenza >= soglia e' un possibile falso positivo, da guardare nelle immagini prodotte.

  python bench/bench_modelli.py --frames D:\\WALL-E\\bench\\frames --atteso bottle [--conf 0.25] [--solo det|prof]
Uscita: D:\\WALL-E\\bench\\rapporti\\modelli-<data>.json e immagini annotate.
"""
import argparse
import glob
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import cartella_dati  # noqa: E402

os.environ.setdefault("HF_HOME", cartella_dati("hf"))
os.environ.setdefault("YOLO_VERBOSE", "False")
MOD = cartella_dati("modelli")
OUT = cartella_dati("bench", "rapporti")
DETECTORI = ["yolo26n.pt", "yolo26s.pt", "yolo26m.pt", "yolo26l.pt", "yolo26m-objv1-150.pt", "yoloe-26m-seg-pf.pt", "yoloe-26l-seg-pf.pt"]
PROF_YOLO = ["yolo26n-depth.pt", "yolo26s-depth.pt", "yolo26m-depth.pt"]
PROF_HF = [("da2-small-rel", "depth-anything/Depth-Anything-V2-Small-hf", 364),
           ("da2-metric-small-364", "depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf", 364),
           ("da2-metric-base-364", "depth-anything/Depth-Anything-V2-Metric-Indoor-Base-hf", 364),
           ("da2-metric-large-364", "depth-anything/Depth-Anything-V2-Metric-Indoor-Large-hf", 364),
           ("da2-metric-large-518", "depth-anything/Depth-Anything-V2-Metric-Indoor-Large-hf", 518)]


def p95(x):
    return round(float(np.percentile(x, 95)), 1) if len(x) else None


def carica(frames):
    import cv2
    fs = sorted(glob.glob(os.path.join(frames, "*.jpg")))
    fs = [f for f in fs if not os.path.basename(f).startswith(("sheet", "ann"))]
    return fs, [cv2.imread(f) for f in fs]


def bench_det(nome, imgs, conf, imgsz, atteso, stamp):
    import cv2
    import torch
    from ultralytics import YOLO
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    base = torch.cuda.memory_allocated()
    m = YOLO(os.path.join(MOD, nome))
    for _ in range(5):
        m.predict(imgs[0], device="cuda:0", half=True, imgsz=imgsz, conf=conf, verbose=False)
    ms, per_frame = [], []
    for i, im in enumerate(imgs):
        torch.cuda.synchronize()
        t = time.perf_counter()
        r = m.predict(im, device="cuda:0", half=True, imgsz=imgsz, conf=conf, verbose=False)[0]
        torch.cuda.synchronize()
        ms.append((time.perf_counter() - t) * 1000)
        det = sorted((r.names[int(b.cls)], round(float(b.conf), 2)) for b in r.boxes)
        per_frame.append(det)
        if i == 0:
            vis = im.copy()
            for b in r.boxes:
                x0, y0, x1, y1 = (int(v) for v in b.xyxy[0].tolist())
                cv2.rectangle(vis, (x0, y0), (x1, y1), (0, 200, 255), 2)
                cv2.putText(vis, f"{r.names[int(b.cls)]} {float(b.conf):.2f}", (x0, max(12, y0 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
            cv2.imwrite(os.path.join(OUT, f"det-{stamp}-{nome[:-3]}.jpg"), vis)
    classi = {}
    for det in per_frame:
        for c, _ in det:
            classi[c] = classi.get(c, 0) + 1
    n = len(imgs)
    # una classe "stabile" compare in quasi tutti i fotogrammi; una che compare ogni tanto e' sfarfallio
    stabili = {c: k for c, k in classi.items() if k >= 0.9 * n}
    sfarf = {c: k for c, k in classi.items() if k < 0.9 * n}
    estranei = {c: k for c, k in classi.items() if c not in atteso}
    return {"modello": nome, "imgsz": imgsz, "conf": conf, "ms": round(float(np.mean(ms)), 1), "ms_p95": p95(ms),
            "vram_mb": round((torch.cuda.max_memory_allocated() - base) / 2**20),
            "classi_su_n_frame": classi, "stabili": sorted(stabili), "sfarfallio": sfarf,
            "non_attese": estranei, "frame": n,
            "conf_media_attese": {c: round(float(np.mean([s for d in per_frame for cc, s in d if cc == c] or [0])), 2) for c in atteso}}


def bench_prof(nome, imgs, stamp):
    import cv2
    import torch
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    base = torch.cuda.memory_allocated()
    mappe, ms = [], []
    if isinstance(nome, str):
        from ultralytics import YOLO
        m = YOLO(os.path.join(MOD, nome))
        f = lambda im: m.predict(im, device="cuda:0", half=True, imgsz=480, verbose=False)[0].depth.data.float().cpu().numpy()   # noqa: E731
        label = nome[:-3]
    else:
        label, rep, lato = nome
        from transformers import AutoModelForDepthEstimation
        mod = AutoModelForDepthEstimation.from_pretrained(rep, dtype=torch.float16).to("cuda:0").eval()
        mean = torch.tensor([0.485, 0.456, 0.406], device="cuda:0", dtype=torch.float16).view(1, 3, 1, 1)
        std = torch.tensor([0.229, 0.224, 0.225], device="cuda:0", dtype=torch.float16).view(1, 3, 1, 1)
        lat = lato // 14 * 14

        def f(im):
            x = torch.from_numpy(im).to("cuda:0")[:, :, [2, 1, 0]].permute(2, 0, 1)[None].half() / 255.0
            x = torch.nn.functional.interpolate(x, size=(lat, lat * 4 // 3 // 14 * 14), mode="bilinear", align_corners=False)
            with torch.inference_mode():
                return mod(pixel_values=(x - mean) / std).predicted_depth[0].float().cpu().numpy()
    for _ in range(3):
        f(imgs[0])
    for im in imgs:
        torch.cuda.synchronize()
        t = time.perf_counter()
        d = f(im)
        torch.cuda.synchronize()
        ms.append((time.perf_counter() - t) * 1000)
        d = np.squeeze(d)
        mappe.append(cv2.resize(d, (160, 120), interpolation=cv2.INTER_AREA))
    M = np.stack(mappe)                                  # N x 120 x 160
    centro = M[:, 40:80, 60:100].reshape(len(M), -1).mean(1)       # valore medio al centro, per ogni fotogramma
    rumore = float(np.std(centro) / max(1e-6, abs(np.mean(centro))))   # su una scena ferma dovrebbe essere ~0
    cv2.imwrite(os.path.join(OUT, f"prof-{stamp}-{label}.png"),
                cv2.applyColorMap((255 * (M[0] - M[0].min()) / max(1e-6, M[0].max() - M[0].min())).astype("uint8"), cv2.COLORMAP_INFERNO))
    res = {"modello": label, "ms": round(float(np.mean(ms)), 1), "ms_p95": p95(ms),
           "vram_mb": round((torch.cuda.max_memory_allocated() - base) / 2**20),
           "valore_centro_medio": round(float(np.mean(centro)), 3), "rumore_relativo_nel_tempo": round(rumore, 4),
           "min": round(float(M.min()), 3), "max": round(float(M.max()), 3)}
    return res, M.mean(0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", default=cartella_dati("bench", "frames"))
    ap.add_argument("--atteso", default="")
    ap.add_argument("--conf", type=float, default=0.25)
    ap.add_argument("--solo", default="")
    ap.add_argument("--stamp", default=time.strftime("%Y%m%d-%H%M"))
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    os.makedirs(OUT, exist_ok=True)
    fs, imgs = carica(a.frames)
    atteso = [c for c in a.atteso.split(",") if c]
    print(f"{len(imgs)} fotogrammi, attese: {atteso}")
    rep = {"frames": len(imgs), "atteso": atteso, "det": [], "prof": []}
    if a.solo in ("", "det"):
        for n in DETECTORI:
            for sz in (480, 640):
                try:
                    r = bench_det(n, imgs, a.conf, sz, atteso, a.stamp)
                    rep["det"].append(r)
                    print(f"{n:24s} {sz} {r['ms']:6.1f} ms (p95 {r['ms_p95']}) VRAM {r['vram_mb']:5d} MB  stabili={r['stabili']} sfarfallio={r['sfarfallio']} non_attese={r['non_attese']}", flush=True)
                except Exception as ex:
                    print(n, sz, "ERRORE", repr(ex)[:200], flush=True)
    if a.solo in ("", "prof"):
        medie = {}
        for n in PROF_YOLO + PROF_HF:
            try:
                r, mean_map = bench_prof(n, imgs, a.stamp)
                rep["prof"].append(r)
                medie[r["modello"]] = mean_map
                print(f"{r['modello']:24s} {r['ms']:6.1f} ms (p95 {r['ms_p95']}) VRAM {r['vram_mb']:5d} MB  centro={r['valore_centro_medio']} rumore={r['rumore_relativo_nel_tempo']}", flush=True)
            except Exception as ex:
                print(str(n)[:30], "ERRORE", repr(ex)[:200], flush=True)
        # accordo tra modelli: correlazione di rango sulla mappa media (in "inverso", cosi' relativa e metrica sono confrontabili)
        from scipy.stats import spearmanr
        nomi = list(medie)
        acc = {}
        for i, x in enumerate(nomi):
            for y in nomi[i + 1:]:
                a1, b1 = medie[x].ravel(), medie[y].ravel()
                if x.startswith("da2-small-rel"):
                    a1 = -a1                      # relativa = inversa (grande = vicino)
                if y.startswith("da2-small-rel"):
                    b1 = -b1
                acc[f"{x} ~ {y}"] = round(float(spearmanr(a1, b1)[0]), 3)
        rep["accordo_spearman"] = acc
    with open(os.path.join(OUT, f"modelli-{a.stamp}.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print("rapporto:", os.path.join(OUT, f"modelli-{a.stamp}.json"))


if __name__ == "__main__":
    main()

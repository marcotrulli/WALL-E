#!/usr/bin/env python3
"""PROVA DI CARICO: percezione continua (YOLO + profondita') + Gemma 4 12B (BIONIC) che decide ogni N secondi
con fotogramma + scena, tutto insieme sulla stessa GPU per qualche minuto.

Misura: picco e media VRAM (ogni 0,5 s), fps e millisecondi della percezione (normale e mentre l'LLM lavora),
tempi dell'LLM, errori. Rapporto in D:\\WALL-E\\bench\\rapporti\\carico-*.json

Uso:  python bench/prova_carico.py [--minuti 3] [--ogni 3] [--profondita fusione] [--limite-gb 16]
"""
import argparse
import base64
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from common import cartella_dati  # noqa: E402
from pc.cervello import pick_model  # noqa: E402
from pc.percezione import MjpegReader, Percezione  # noqa: E402

API = "http://127.0.0.1:5000/v1"
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["azione", "occhi", "osservazione"],
          "properties": {"azione": {"type": "string", "enum": ["avanza", "gira_sinistra", "gira_destra", "fermati", "guarda_intorno"]},
                         "occhi": {"type": "string", "enum": ["aperti", "curiosi", "felici", "sorpresi", "spaventati"]},
                         "osservazione": {"type": "string", "maxLength": 160}}}


def vram():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout.strip().split(",")
    return int(out[0]), int(out[1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minuti", type=float, default=3)
    ap.add_argument("--ogni", type=float, default=3.0)
    ap.add_argument("--profondita", default="fusione")
    ap.add_argument("--pi", default=__import__("common").PI_IP)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    model = pick_model(API)
    print("LLM caricato:", model)
    v0, _ = vram()
    P = Percezione(profondita=args.profondita)
    rd = MjpegReader(f"http://{args.pi}:8080/stream")
    stop = threading.Event()
    llm_busy = threading.Event()
    scenes, samples, llm = [], [], []

    def on_scene(sc):
        scenes.append((time.time(), sc["ms"]["yolo"] + sc["ms"]["prof"], llm_busy.is_set()))

    threading.Thread(target=P.run, args=(rd, on_scene, stop), daemon=True).start()

    def sampler():
        while not stop.is_set():
            m, u = vram()
            samples.append((time.time(), m, u, llm_busy.is_set()))
            time.sleep(0.5)
    threading.Thread(target=sampler, daemon=True).start()

    end = time.time() + args.minuti * 60
    n = 0
    while time.time() < end:
        t_next = time.time() + args.ogni
        if rd.jpg and P.scene:
            from PIL import Image
            im = Image.open(io.BytesIO(rd.jpg)).convert("RGB")
            im.thumbnail((768, 768))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
            payload = {"model": model, "max_tokens": 120, "temperature": 0.3, "reasoning_effort": "none",
                       "messages": [{"role": "system", "content": "Sei il regista di WALL-E, un robot su cingoli che sta esplorando casa. "
                                                                  "Decidi il prossimo passo dalla scena. Solo JSON."},
                                    {"role": "user", "content": [
                                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}},
                                        {"type": "text", "text": "[" + P.summary_text() + "] Cosa fai adesso?"}]}],
                       "response_format": {"type": "json_schema", "json_schema": {"name": "passo", "strict": True, "schema": SCHEMA}}}
            llm_busy.set()
            t0 = time.time()
            try:
                req = urllib.request.Request(API + "/chat/completions", json.dumps(payload).encode(), {"Content-Type": "application/json"})
                d = json.loads(urllib.request.urlopen(req, timeout=60).read())
                ans = json.loads(d["choices"][0]["message"]["content"])
                llm.append({"s": round(time.time() - t0, 2), "ok": True, "risposta": ans})
            except Exception as ex:
                llm.append({"s": round(time.time() - t0, 2), "ok": False, "errore": str(ex)[:120]})
            llm_busy.clear()
            n += 1
            if n % 5 == 0:
                last = [s for s in scenes if time.time() - s[0] < 5]
                print(f"  {n} decisioni · LLM {llm[-1]['s']} s · percezione {len(last) / 5:.1f} fps · VRAM {samples[-1][1]} MB · GPU {samples[-1][2]}%")
        time.sleep(max(0, t_next - time.time()))
    stop.set()
    rd.stop()
    time.sleep(1)

    import numpy as np
    ms_free = [m for _, m, b in scenes if not b]
    ms_busy = [m for _, m, b in scenes if b]
    dur = scenes[-1][0] - scenes[0][0] if len(scenes) > 1 else 1
    lat = [x["s"] for x in llm if x["ok"]]
    res = {"profondita": args.profondita, "minuti": args.minuti, "vram_prima_mb": v0,
           "vram_picco_mb": max(m for _, m, _, _ in samples), "vram_media_mb": round(float(np.mean([m for _, m, _, _ in samples]))),
           "gpu_uso_medio_pct": round(float(np.mean([u for _, _, u, _ in samples]))),
           "percezione_fps": round(len(scenes) / dur, 1),
           "percezione_ms": round(float(np.mean(ms_free)), 1) if ms_free else None,
           "percezione_ms_con_llm": round(float(np.mean(ms_busy)), 1) if ms_busy else None,
           "percezione_ms_p95_con_llm": round(float(np.percentile(ms_busy, 95)), 1) if ms_busy else None,
           "llm_decisioni": len(llm), "llm_errori": sum(1 for x in llm if not x["ok"]),
           "llm_s_media": round(float(np.mean(lat)), 2) if lat else None,
           "llm_s_p95": round(float(np.percentile(lat, 95)), 2) if lat else None,
           "esempi_llm": [x.get("risposta") for x in llm[-3:]]}
    path = cartella_dati("bench", "rapporti", time.strftime("carico-%Y%m%d-%H%M.json"))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    print("rapporto:", path)


if __name__ == "__main__":
    main()

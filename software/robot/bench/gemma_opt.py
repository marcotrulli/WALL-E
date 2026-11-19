#!/usr/bin/env python3
"""Ottimizzazione di Gemma 4 12B in BIONIC: prova diverse impostazioni di caricamento e misura VRAM reale,
tempo di una decisione del cervello, tempo di un fotogramma e token/s. Scrive la configurazione migliore
come impostazione predefinita del modello in BIONIC (apps/bionic/.internal/user-concrete-model-default-config).

Uso:  python bench/gemma_opt.py [--applica NOME]
"""
import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common import cartella_dati  # noqa: E402
import bench_llm as B  # noqa: E402

MODEL = "google/gemma-4-12b"
CFG_DIR = os.path.join(os.path.expanduser("~"), ".lmstudio", "apps", "bionic", ".internal", "user-concrete-model-default-config")
CFG_FILE = os.path.join(CFG_DIR, "google", "gemma-4-12b.json")

VARIANTS = {
    "base_8k":       {"ctx": 8192},
    "fa_8k":         {"ctx": 8192, "fa": True},
    "fa_kvq8_8k":    {"ctx": 8192, "fa": True, "kv": "q8_0"},
    "fa_kvq8_8k_b512": {"ctx": 8192, "fa": True, "kv": "q8_0", "batch": 512},
    "fa_kvq8_4k_b512": {"ctx": 4096, "fa": True, "kv": "q8_0", "batch": 512},
    "fa_kvq8_16k_b512": {"ctx": 16384, "fa": True, "kv": "q8_0", "batch": 512},
}


def write_cfg(v):
    fields = [{"key": "llm.load.contextLength", "value": v["ctx"]},
              {"key": "llm.load.numParallelSessions", "value": 1},
              {"key": "llm.load.llama.acceleration.offloadRatio", "value": 1}]
    if "fa" in v:
        fields.append({"key": "llm.load.llama.flashAttention", "value": v["fa"]})
    if "kv" in v:
        fields.append({"key": "llm.load.llama.kCacheQuantizationType", "value": {"checked": True, "value": v["kv"]}})
        fields.append({"key": "llm.load.llama.vCacheQuantizationType", "value": {"checked": True, "value": v["kv"]}})
    if "batch" in v:
        fields.append({"key": "llm.load.llama.evalBatchSize", "value": v["batch"]})
    os.makedirs(os.path.dirname(CFG_FILE), exist_ok=True)
    with open(CFG_FILE, "w", encoding="utf-8") as f:
        json.dump({"preset": "", "operation": {"fields": [{"key": "llm.prediction.temperature", "value": 0.3}]},
                   "load": {"fields": fields}}, f, indent=2)


def wait_base(base):
    for _ in range(30):
        time.sleep(1)
        if B.vram_mb() <= base + 300:
            return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--applica", default=None, help="scrive solo questa variante come predefinita e la carica")
    ap.add_argument("--varianti", default=",".join(VARIANTS))
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if args.applica:
        write_cfg(VARIANTS[args.applica])
        B.lms("unload", "--all")
        code, out = B.lms("load", MODEL, "-y", "--ttl", "86400")
        print(out[-300:])
        return

    cat = B.build_catalog(B.load_config())
    frames = sorted(glob.glob(cartella_dati("bench", "rapporti", "bench-*-foto*.jpg")))[-3:]
    jpgs = [open(f, "rb").read() for f in frames]
    B.lms("unload", "--all")
    time.sleep(3)
    base = B.vram_mb()
    print("VRAM di base:", base, "MB")
    res = []
    for name in args.varianti.split(","):
        v = VARIANTS[name]
        write_cfg(v)
        t0 = time.time()
        code, out = B.lms("load", MODEL, "--identifier", B.IDENT, "-y")
        if code != 0:
            print(name, "caricamento fallito", out[-200:])
            continue
        load_s = time.time() - t0
        B.post({"model": B.IDENT, "max_tokens": 5, "messages": [{"role": "user", "content": "ciao"}]})
        # una richiesta con immagine per allocare tutto, poi misura
        vis = []
        for jpg in jpgs:
            payload = {"model": B.IDENT, "max_tokens": 200, "temperature": 0.2,
                       "messages": [{"role": "system", "content": B.SCENE_PROMPT},
                                    {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + B.resize_b64(jpg, 768)}},
                                                                 {"type": "text", "text": "Cosa vede WALL-E adesso?"}]}],
                       "response_format": {"type": "json_schema", "json_schema": {"name": "scena", "strict": True, "schema": B.SCENE_SCHEMA}}}
            _, dt = B.post(payload)
            vis.append(dt)
        vram = (B.vram_mb() - base) / 1024
        speed = B.stream_speed(200)
        dec = B.test_decisions(cat)
        r = {"variante": name, **v, "vram_gb": round(vram, 2), "caricamento_s": round(load_s, 1),
             "visione_s": round(sum(vis) / len(vis), 2), "token_al_s": speed["token_al_s"],
             "decisione_s": B.avg([d.get("secondi") for d in dec]), "giuste": sum(1 for d in dec if d.get("giusto"))}
        res.append(r)
        print(json.dumps(r, ensure_ascii=False))
        B.lms("unload", "--all")
        wait_base(base)
    out = cartella_dati("bench", "rapporti", "gemma-opt-" + time.strftime("%Y%m%d-%H%M") + ".json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"vram_base_mb": base, "risultati": res}, f, indent=1)
    print("rapporto:", out)


if __name__ == "__main__":
    main()

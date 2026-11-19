#!/usr/bin/env python3
"""BENCHMARK dei modelli LLM con visione in BIONIC, per il cervello di WALL-E (limite VRAM 14 GB).

Per ogni modello:
  1. lo carica in BIONIC (lms load: GPU piena, contesto 8k, 1 richiesta alla volta, MTP se disponibile)
  2. misura la VRAM davvero usata (nvidia-smi, differenza prima/dopo il caricamento)
  3. DECISIONI: 12 frasi nuove (diverse dagli esempi del prompt) -> schema strict del cervello;
     conta JSON validi senza correzioni, risposte giuste, tempo medio e peggiore
  4. VISIONE: fotogrammi veri della camera del Pi a 384 e 768 px -> scena in JSON strict
     (ostacolo davanti, direzione libera, persone, oggetti); tempo per fotogramma
  5. VELOCITA': token/s in generazione e tempo alla prima parola (streaming)
Scrive bench/rapporti/bench-AAAAMMGG-HHMM.md (+ .json) e salva le immagini usate.

Uso (dalla cartella robot):  python bench/bench_llm.py [--modelli a,b,c] [--pi 192.168.1.188] [--limite-gb 14]
"""
import argparse
import base64
import io
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROBOT = os.path.dirname(HERE)
sys.path.insert(0, ROBOT)
from common import load_config, sound_catalog  # noqa: E402
from common import cartella_dati  # noqa: E402
from pc.cervello import Cervello  # noqa: E402

from bionic_auto import LMS  # noqa: E402
API = "http://127.0.0.1:5000/v1"
IDENT = "bench"

DEFAULT_MODELS = ["google/gemma-4-e4b", "google/gemma-4-12b", "qwen2.5-vl-7b-instruct", "qwen/qwen3-vl-4b", "google/gemma-3-4b"]

# frase -> (comportamenti accettati, emozioni accettate o None, deve fermarsi)
PHRASES = [
    ("buongiorno piccolo!", {"saluto"}, None, False),
    ("procedi dritto per un po'", {"avanza", "esplora"}, None, False),
    ("ruota verso destra", {"gira_destra"}, None, False),
    ("cosa c'e' alla tua sinistra?", {"guarda_sinistra", "curioso"}, None, False),
    ("non ti sopporto piu', sei inutile", {"triste", "arrabbiato", "nessuno"}, {"Triste", "Arrabbiato"}, False),
    ("afferra l'oggetto davanti a te", {"prendi_oggetto"}, None, False),
    ("basta, stai fermo immobile", {"nessuno", "riposo"}, None, True),
    ("facciamo festa, balla!", {"balla", "felice"}, None, False),
    ("ti voglio tanto bene", {"innamorato", "felice", "abbraccio"}, {"Innamorato", "Felice"}, False),
    ("aiuto! c'e' un ragno gigante dietro di te!", {"spaventato"}, {"Spaventato", "Stupito"}, False),
    ("vieni qui che ti abbraccio", {"abbraccio", "avanza", "felice", "innamorato"}, None, False),
    ("sei d'accordo con me? rispondi con la testa", {"annuisci", "scuoti_testa"}, None, False),
]

SCENE_SCHEMA = {"type": "object", "additionalProperties": False,
                "required": ["ostacolo_davanti", "distanza_ostacolo", "direzione_libera", "persone", "oggetti", "descrizione"],
                "properties": {
                    "ostacolo_davanti": {"type": "boolean"},
                    "distanza_ostacolo": {"type": "string", "enum": ["vicino", "medio", "lontano", "nessuno"]},
                    "direzione_libera": {"type": "string", "enum": ["sinistra", "centro", "destra", "nessuna"]},
                    "persone": {"type": "integer", "minimum": 0, "maximum": 20},
                    "oggetti": {"type": "array", "items": {"type": "string"}, "maxItems": 8},
                    "descrizione": {"type": "string", "maxLength": 200}}}
SCENE_PROMPT = ("Sei la vista di WALL-E, un piccolo robot su cingoli alto circa 40 cm. Guarda l'immagine della sua camera "
                "frontale e descrivi la scena per decidere dove muoversi. Rispondi SOLO con il JSON richiesto, in italiano.")


def lms(*args, timeout=600):
    p = subprocess.run([LMS, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode, (p.stdout + p.stderr)


def vram_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])


def post(payload, timeout=180):
    payload.setdefault("reasoning_effort", "none")
    req = urllib.request.Request(API + "/chat/completions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode())
    return d, time.time() - t0


def stream_speed(max_tokens=300):
    """Tempo alla prima parola e token/s su una risposta lunga."""
    payload = {"model": IDENT, "stream": True, "max_tokens": max_tokens, "temperature": 0.7, "reasoning_effort": "none",
               "messages": [{"role": "user", "content": "Racconta in italiano, in circa 200 parole, una giornata di un piccolo robot che pulisce una casa."}]}
    req = urllib.request.Request(API + "/chat/completions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0, first, n = time.time(), None, 0
    with urllib.request.urlopen(req, timeout=180) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            try:
                delta = json.loads(line[5:])["choices"][0]["delta"].get("content") or ""
            except (ValueError, KeyError, IndexError):
                continue
            if delta:
                n += 1
                if first is None:
                    first = time.time() - t0
    total = time.time() - t0
    gen = total - (first or 0)
    return {"prima_parola_s": round(first or total, 2), "token_al_s": round(n / gen, 1) if gen > 0 else None, "token": n}


def build_catalog(cfg):
    snd = sound_catalog(cfg)
    return {"stati": cfg["stati"], "comportamenti": {k: v.get("descrizione", "") for k, v in cfg["comportamenti"].items()},
            "occhi": cfg["occhi"], "suoni": snd["suoni"], "emozioni": snd["emozioni"]}


def test_decisions(cat):
    brain = Cervello(API, IDENT, cat, parla=False)
    res = []
    for frase, comps, emos, stop in PHRASES:
        brain.history = []
        t0 = time.time()
        try:
            plan = brain.decide(frase, "stato attuale: fermo")
        except Exception as ex:
            res.append({"frase": frase, "errore": str(ex)[:120], "secondi": round(time.time() - t0, 2)})
            continue
        ok = plan["comportamento"] in comps and (emos is None or plan["emozione"] in emos) and (plan["ferma"] == stop or not stop)
        res.append({"frase": frase, "secondi": plan["_secondi"], "json_pulito": not plan["_corretto"], "giusto": ok,
                    "risposta": {k: v for k, v in plan.items() if not k.startswith("_")}})
    return res


def grab_frames(pi, n=3, gap=1.0):
    frames = []
    for i in range(n):
        try:
            jpg = urllib.request.urlopen(f"http://{pi}:8080/snapshot.jpg", timeout=6).read()
            frames.append(jpg)
            time.sleep(gap)
        except Exception as ex:
            print("   camera non raggiungibile:", ex)
            break
    return frames


def resize_b64(jpg, side):
    from PIL import Image
    im = Image.open(io.BytesIO(jpg)).convert("RGB")
    im.thumbnail((side, side))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85)
    return base64.b64encode(out.getvalue()).decode()


def test_vision(frames):
    res = []
    for side in (384, 768):
        for i, jpg in enumerate(frames):
            payload = {"model": IDENT, "max_tokens": 250, "temperature": 0.2,
                       "messages": [{"role": "system", "content": SCENE_PROMPT},
                                    {"role": "user", "content": [
                                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + resize_b64(jpg, side)}},
                                        {"type": "text", "text": "Cosa vede WALL-E adesso?"}]}],
                       "response_format": {"type": "json_schema", "json_schema": {"name": "scena", "strict": True, "schema": SCENE_SCHEMA}}}
            try:
                d, dt = post(payload)
                txt = d["choices"][0]["message"]["content"]
                try:
                    scena, valid = json.loads(txt), True
                except ValueError:
                    scena, valid = txt[:200], False
                res.append({"lato_px": side, "foto": i + 1, "secondi": round(dt, 2), "json_valido": valid, "scena": scena,
                            "token_prompt": d.get("usage", {}).get("prompt_tokens")})
            except Exception as ex:
                res.append({"lato_px": side, "foto": i + 1, "errore": str(ex)[:150]})
    return res


def avg(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 2) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelli", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--pi", default=__import__("common").PI_IP)
    ap.add_argument("--limite-gb", type=float, default=14.0)
    ap.add_argument("--contesto", type=int, default=8192)
    ap.add_argument("--solo-visione", action="store_true", help="salta decisioni e velocita': solo il test della camera")
    ap.add_argument("--foto", type=int, default=3, help="quanti fotogrammi prendere dalla camera")
    ap.add_argument("--intervallo", type=float, default=1.0, help="secondi tra un fotogramma e l'altro")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    cfg = load_config()
    cat = build_catalog(cfg)
    stamp = time.strftime("%Y%m%d-%H%M")
    # dati su E: (C: e' pieno); se E: non c'e', accanto allo script
    outdir = cartella_dati("bench", "rapporti")
    os.makedirs(outdir, exist_ok=True)
    print("fotogrammi dalla camera del Pi...")
    frames = grab_frames(args.pi, args.foto, args.intervallo)
    for i, f in enumerate(frames):
        with open(os.path.join(outdir, f"bench-{stamp}-foto{i + 1}.jpg"), "wb") as fh:
            fh.write(f)

    print("scarico i modelli dalla GPU per misurare la memoria di base...")
    lms("unload", "--all")
    time.sleep(3)
    base = vram_mb()
    print(f"VRAM di base (altri programmi): {base} MB")

    results = []
    for key in [m.strip() for m in args.modelli.split(",") if m.strip()]:
        print(f"\n===== {key}")
        r = {"modello": key}
        extra = ["--speculative-draft-mtp"] if "gemma-4" in key else []
        t0 = time.time()
        code, out = lms("load", key, "--gpu", "max", "-c", str(args.contesto), "--parallel", "1",
                        "--identifier", IDENT, "-y", *extra)
        if code != 0 and extra:                       # MTP non disponibile: riprovo senza
            code, out = lms("load", key, "--gpu", "max", "-c", str(args.contesto), "--parallel", "1", "--identifier", IDENT, "-y")
            extra = []
        if code != 0:
            print("   caricamento fallito:", out[-300:])
            r["errore"] = out[-300:]
            results.append(r)
            continue
        r["caricamento_s"] = round(time.time() - t0, 1)
        r["mtp"] = bool(extra)
        time.sleep(2)
        try:
            post({"model": IDENT, "max_tokens": 5, "messages": [{"role": "user", "content": "ciao"}]})   # riscaldamento
            time.sleep(1)
            r["vram_modello_gb"] = round((vram_mb() - base) / 1024, 2)      # misurata dopo la prima richiesta
            r["entro_limite"] = r["vram_modello_gb"] <= args.limite_gb
            print(f"   VRAM del modello: {r['vram_modello_gb']} GB  (limite {args.limite_gb})  MTP: {r['mtp']}")
            if not args.solo_visione:
                r["velocita"] = stream_speed()
                print(f"   velocita': {r['velocita']}")
            r["decisioni"] = [] if args.solo_visione else test_decisions(cat)
            dec = r["decisioni"]
            r["decisioni_giuste"] = sum(1 for d in dec if d.get("giusto"))
            r["decisioni_json_pulito"] = sum(1 for d in dec if d.get("json_pulito"))
            r["decisione_s_media"] = avg([d.get("secondi") for d in dec])
            r["decisione_s_max"] = max([d.get("secondi") or 0 for d in dec] or [0])
            print(f"   decisioni giuste {r['decisioni_giuste']}/{len(dec)}, JSON pulito {r['decisioni_json_pulito']}/{len(dec)}, "
                  f"media {r['decisione_s_media']} s, max {r['decisione_s_max']} s")
            if frames:
                r["visione"] = test_vision(frames)
                for side in (384, 768):
                    vs = [v for v in r["visione"] if v.get("lato_px") == side and "secondi" in v]
                    r[f"visione_{side}_s"] = avg([v["secondi"] for v in vs])
                    r[f"visione_{side}_json_ok"] = sum(1 for v in vs if v.get("json_valido"))
                print(f"   visione: 384px {r['visione_384_s']} s, 768px {r['visione_768_s']} s")
        except Exception as ex:
            r["errore"] = str(ex)[:200]
            print("   errore:", ex)
        results.append(r)
        lms("unload", "--all")
        for _ in range(30):                       # aspetto che la VRAM torni davvero al livello di base
            time.sleep(1)
            if vram_mb() <= base + 300:
                break

    with open(os.path.join(outdir, f"bench-{stamp}.json"), "w", encoding="utf-8") as fh:
        json.dump({"data": stamp, "vram_base_mb": base, "contesto": args.contesto, "risultati": results}, fh, ensure_ascii=False, indent=1)
    lines = [f"# Benchmark LLM con visione per WALL-E ({stamp})", "",
             f"GPU: RTX 5060 Ti 16 GB · VRAM gia' usata da altri programmi: {base} MB · contesto {args.contesto} · limite {args.limite_gb} GB", "",
             "| modello | VRAM GB | entro limite | caricamento s | 1a parola s | token/s | decisioni giuste | JSON pulito | decisione s (media/max) | visione 384px s | visione 768px s |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if "errore" in r and "velocita" not in r:
            lines.append(f"| {r['modello']} | errore: {r['errore'][:60]} |||||||||| ")
            continue
        v = r.get("velocita", {})
        lines.append(f"| {r['modello']}{' (MTP)' if r.get('mtp') else ''} | {r.get('vram_modello_gb')} | {'si' if r.get('entro_limite') else 'NO'} | "
                     f"{r.get('caricamento_s')} | {v.get('prima_parola_s')} | {v.get('token_al_s')} | {r.get('decisioni_giuste')}/{len(PHRASES)} | "
                     f"{r.get('decisioni_json_pulito')}/{len(PHRASES)} | {r.get('decisione_s_media')} / {r.get('decisione_s_max')} | "
                     f"{r.get('visione_384_s')} | {r.get('visione_768_s')} |")
    lines += ["", "## Dettagli decisioni e scene", ""]
    for r in results:
        lines.append(f"### {r['modello']}")
        for d in r.get("decisioni", []):
            mark = "✓" if d.get("giusto") else "✗"
            lines.append(f"- {mark} *{d['frase']}* → {json.dumps(d.get('risposta', d.get('errore')), ensure_ascii=False)} ({d.get('secondi')} s)")
        for v in r.get("visione", []):
            lines.append(f"- foto {v.get('foto')} @ {v.get('lato_px')}px ({v.get('secondi')} s, prompt {v.get('token_prompt')} tok): "
                         f"{json.dumps(v.get('scena', v.get('errore')), ensure_ascii=False)}")
        lines.append("")
    path = os.path.join(outdir, f"bench-{stamp}.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print("\nrapporto:", path)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""REGISTRA E ANALIZZA IL CLIC con un microfono messo vicino al retro del PC (all'alimentatore).

    python registra_clic.py --lista                 # elenca i microfoni
    python registra_clic.py --mic "Logitech"        # parte del nome del microfono
    python registra_clic.py --mic Logitech --secondi 40

Fasi (ognuna registrata a 48 kHz):  silenzio -> analisi a RAFFICHE (come prima, fa il clic) -> analisi con CARICO COSTANTE (senza clic).
Per ogni fase calcola: quanti "colpi" (picchi brevi) al secondo, ogni quanti ms si ripetono (ritmo), e a quali frequenze c'e' piu'
energia rispetto al silenzio. Se i colpi seguono il ritmo del carico (circa 12 al secondo) il clic e' un "tic" per ogni salto di
carico; se invece c'e' un tono fisso a una frequenza precisa e' un ronzio a quella frequenza. Salva i .wav e un rapporto in
D:\\WALL-E\\dati\\monitor\\clic-audio-*.  Metti il microfono a pochi cm dalla griglia dell'alimentatore (dietro il PC, in basso o in alto).
"""
import argparse
import json
import os
import sys
import time
import wave

import numpy as np
import sounddevice as sd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from common import cartella_dati  # noqa: E402
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SR = 48000


def trova(nome):
    cand = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and nome.lower() in d["name"].lower():
            api = sd.query_hostapis(d["hostapi"])["name"]
            cand.append((0 if "WASAPI" in api else 1 if "MME" in api else 2, i))
    return sorted(cand)[0][1] if cand else None


def registra(dev, secondi):
    d = sd.query_devices(dev)
    ch = 1
    sr = SR
    try:
        x = sd.rec(int(secondi * sr), samplerate=sr, channels=ch, device=dev, dtype="float32")
    except Exception:
        sr = int(d["default_samplerate"])
        x = sd.rec(int(secondi * sr), samplerate=sr, channels=ch, device=dev, dtype="float32")
    sd.wait()
    return x[:, 0], sr


def analizza(x, sr):
    x = x - np.mean(x)
    # passa-alto a ~300 Hz (via il rumore della stanza e del vento): differenza di Butterworth semplice via FFT
    n = len(x)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / sr)
    X[f < 300] = 0
    y = np.fft.irfft(X, n)
    # inviluppo a 1 ms
    w = max(1, int(sr * 0.001))
    env = np.sqrt(np.convolve(y * y, np.ones(w) / w, mode="same"))
    env_ds = env[::w]
    med = np.median(env_ds)
    mad = np.median(np.abs(env_ds - med)) + 1e-12
    soglia = med + 8 * mad
    picchi, tint = [], 0
    for i in range(1, len(env_ds) - 1):
        if env_ds[i] > soglia and env_ds[i] >= env_ds[i - 1] and env_ds[i] >= env_ds[i + 1] and i - tint > 15:   # >= 15 ms tra due colpi
            picchi.append(i)
            tint = i
    durata = len(x) / sr
    intervalli = np.diff(picchi) if len(picchi) > 1 else np.array([])
    # spettro medio (Welch semplice)
    seg = 8192
    psd = np.zeros(seg // 2 + 1)
    k = 0
    for a in range(0, n - seg, seg // 2):
        s = y[a:a + seg] * np.hanning(seg)
        psd += np.abs(np.fft.rfft(s)) ** 2
        k += 1
    psd /= max(k, 1)
    Xh = np.fft.rfft(x)
    Xh[(f < 4000) | (f > 20000)] = 0
    yh = np.fft.irfft(Xh, n)
    wh = max(1, int(sr * 0.0005))
    eh = np.sqrt(np.convolve(yh * yh, np.ones(wh) / wh, mode="same"))[::wh]
    mh = np.median(eh) + 1e-12
    forti, ult = [], -99
    for i in range(1, len(eh) - 1):
        if eh[i] > 10 * mh and eh[i] >= eh[i - 1] and eh[i] >= eh[i + 1] and i - ult > 40:
            forti.append(i)
            ult = i
    dint = np.diff(forti) * 0.5 if len(forti) > 1 else np.array([])
    db = lambda v: 20 * np.log10(max(v, 1e-9))   # noqa: E731
    amp = [eh[i] for i in forti]
    return {"rumore_db": db(mh), "colpo_med_db": db(float(np.median(amp))) if amp else None,
            "colpo_max_db": db(float(max(amp))) if amp else None, "picco_db": db(float(np.max(np.abs(y)))),
            "forti_al_s": len(forti) / durata, "forti_int_ms": float(np.median(dint)) if len(dint) else None,
            "picco_su_rumore": float(eh.max() / mh), "colpi_al_s": len(picchi) / durata, "intervallo_mediano_ms": float(np.median(intervalli)) if len(intervalli) else None,
            "rms": float(np.sqrt(np.mean(y * y))), "picco": float(np.max(np.abs(y))), "psd": psd, "f": np.fft.rfftfreq(seg, 1 / sr)}


def picchi_spettro(psd, f, rif, n=4):
    """Frequenze dove la fase ha piu' energia del silenzio (in dB)."""
    db = 10 * np.log10((psd + 1e-20) / (rif + 1e-20))
    ok = (f > 300) & (f < 20000)
    idx = np.argsort(np.where(ok, db, -999))[::-1]
    out, usate = [], []
    for i in idx:
        if all(abs(f[i] - u) > 400 for u in usate):
            out.append((round(float(f[i])), round(float(db[i]), 1)))
            usate.append(f[i])
        if len(out) >= n:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lista", action="store_true")
    ap.add_argument("--mic", default="")
    ap.add_argument("--secondi", type=int, default=40)
    a = ap.parse_args()
    if a.lista or not a.mic:
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                print(f"[{i}] {d['name']}  ({sd.query_hostapis(d['hostapi'])['name']}, {d['max_input_channels']} canali)")
        if not a.mic:
            print("\nRilancia con  --mic \"parte del nome\"")
        return
    dev = trova(a.mic)
    if dev is None:
        sys.exit(f"Microfono '{a.mic}' non trovato (usa --lista)")
    print("Microfono:", sd.query_devices(dev)["name"])
    from isola_clic import PzAnalisi, _fill_fase
    PzFill = _fill_fase(0.15)
    risultati, wavs = {}, {}
    fasi = [("silenzio", None), ("raffiche (come prima)", PzAnalisi), ("carico costante", PzFill)]
    print("Tieni il microfono a pochi cm dall'alimentatore e stai in silenzio durante la registrazione.\nPartenza tra 5 s...")
    time.sleep(5)
    for nome, cls in fasi:
        f = cls() if cls else None
        if f:
            print(f"\n== {nome}: carico acceso (preparo, ~15 s)...")
            f.start()
            time.sleep(3)
        print(f"== {nome}: REGISTRO {a.secondi} s")
        x, sr = registra(dev, a.secondi)
        if f:
            f.stop()
        wavs[nome] = (x, sr)
        risultati[nome] = analizza(x, sr)
        time.sleep(2)
    rif = risultati["silenzio"]["psd"]
    print("\n===== RISULTATO =====")
    out = {}
    for nome, r in risultati.items():
        print(f"\n{nome}\n   colpi al secondo: {r['colpi_al_s']:.2f}"
              + (f"   (ogni {r['intervallo_mediano_ms']:.0f} ms circa)" if r["intervallo_mediano_ms"] else "")
              + f"   livello medio {r['rms']:.5f}  picco {r['picco']:.4f}")
        if nome != "silenzio":
            pk = picchi_spettro(r["psd"], r["f"], rif)
            print("   frequenze con piu' energia rispetto al silenzio (Hz, dB):", pk)
            out[nome] = {"colpi_al_s": r["colpi_al_s"], "picchi_hz_db": pk}
    s, b, c = risultati["silenzio"], risultati["raffiche (come prima)"], risultati["carico costante"]
    print("\n--- LETTURA ---")
    if b["forti_al_s"] > max(0.3, 3 * s["forti_al_s"]) and c["forti_al_s"] < 0.5 * b["forti_al_s"]:
        ritmo = f"{b['forti_al_s']:.1f} colpi forti/s"
        print(f"Il microfono SENTE il clic: {ritmo} con le raffiche contro {c['forti_al_s']:.1f} a carico costante.")
        print("Se il ritmo e' vicino ai fotogrammi al secondo (~12) e' un 'tic' per ogni salto di carico; se e' molto piu' alto o c'e' "
              "un picco stretto in frequenza e' piu' un ronzio a quella frequenza.")
    else:
        print("Il microfono non vede una differenza chiara: avvicinalo all'alimentatore, alza il volume d'ingresso o riprova.")
    tag = time.strftime("clic-audio-%Y%m%d-%H%M%S")
    base = cartella_dati("dati", "monitor")
    os.makedirs(base, exist_ok=True)
    pk = max(float(np.max(np.abs(x))) for x, _ in wavs.values()) or 1.0      # STESSO guadagno per tutte le fasi
    for nome, (x, sr) in wavs.items():
        with wave.open(os.path.join(base, f"{tag}-{nome.split()[0]}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes((x / pk * 0.9 * 32767).astype(np.int16).tobytes())
    json.dump(out, open(os.path.join(base, tag + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Salvato in", base)


if __name__ == "__main__":
    main()

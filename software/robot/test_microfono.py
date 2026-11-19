#!/usr/bin/env python3
"""Prova del microfono Kinect: misura il rumore di fondo, poi (a scelta) fa parlare le casse oppure ascolta te,
e dice quanto forte arriva la voce e cosa capisce Whisper.

    python test_microfono.py            # parla TU dopo il "via" (5 secondi)
    python test_microfono.py --casse    # la frase la dice la voce di Windows dalle casse ASUS
Buono: voce almeno 5-10 volte il rumore. Se e' meno: Impostazioni Windows -> Sistema -> Audio -> Input ->
"Gruppo microfoni (Kinect USB Audio)" -> volume 100 (e avvicinati / alza le casse).
"""
import argparse
import os
import sys
import time

import numpy as np
import sounddevice as sd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
from pc.voce import _cuda_dll_path, pulisci  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--casse", action="store_true")
    ap.add_argument("--frase", default="Wall-E, vai avanti per favore.")
    args = ap.parse_args()
    _cuda_dll_path()
    import assistente as asm
    dev = next(i for i in asm.input_candidates("Kinect") if sd.query_hostapis(sd.query_devices(i)["hostapi"])["name"] == "MME")
    rms = lambda x: float(np.sqrt((x ** 2).mean()))   # noqa: E731
    buf = []
    with sd.InputStream(device=dev, channels=4, samplerate=16000, dtype="float32", blocksize=480,
                        callback=lambda x, f, t, s: buf.append(x.mean(axis=1).copy())):
        print("misuro il rumore (silenzio, 1,5 s)...")
        time.sleep(1.5)
        n0 = len(buf)
        if args.casse:
            print("le casse dicono:", args.frase)
            asm.Voice(asm.find_device("ASUS", "output")).say(args.frase)
            time.sleep(0.5)
        else:
            print(">>> VIA: parla adesso (5 s), per esempio: \"Wall-E, vai avanti\"")
            time.sleep(5)
    a = np.concatenate(buf)
    noise, voice = rms(a[:n0]), rms(a[n0:])
    print(f"rumore {noise:.5f} · voce {voice:.5f} · rapporto x{voice / max(noise, 1e-9):.1f}  "
          f"({'OK' if voice / max(noise, 1e-9) >= 5 else 'TROPPO BASSO: alza il volume del Kinect in Windows'})")
    m = asm.load_whisper("large-v3-turbo")
    x = np.concatenate([a[max(0, n0 - 5000):n0], a[n0:]])
    print("Whisper capisce:", repr(asm.transcribe(m, pulisci(x))))


if __name__ == "__main__":
    main()

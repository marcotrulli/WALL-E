#!/usr/bin/env python3
"""Porta BIONIC allo stato giusto, da solo: app accesa -> server sulla porta 5000 -> Gemma 4 12B caricato.
Ogni passo viene saltato se e' gia' a posto. Esce con 0 se l'LLM e' pronto, 1 altrimenti.
    python bionic_auto.py [--modello google/gemma-4-12b] [--porta 5000]"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

import shutil

# riga di comando di BIONIC / LM Studio: ~/.lmstudio/bin/lms(.exe), oppure "lms" nel PATH (Linux). WALLE_LMS la sceglie a mano.
LMS = os.environ.get("WALLE_LMS") or os.path.join(os.path.expanduser("~"), ".lmstudio", "bin", "lms.exe" if os.name == "nt" else "lms")
if not os.path.exists(LMS):
    LMS = shutil.which("lms") or LMS
# l'app: su Windows Bionic.exe; su Linux un AppImage/eseguibile indicato con WALLE_LLM_APP (facoltativo: basta il server acceso)
APP = os.environ.get("WALLE_LLM_APP") or (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Bionic", "Bionic.exe")
                                          if os.name == "nt" else "")


def get(url, t=3):
    with urllib.request.urlopen(url, timeout=t) as r:
        return json.load(r)


def caricati(porta):
    try:
        d = get(f"http://127.0.0.1:{porta}/api/v0/models").get("data", [])
        return [m["id"] for m in d if m.get("state") == "loaded" and m.get("type") in ("llm", "vlm")]
    except Exception:
        return None          # server spento


def lms(*a, t=300):
    return subprocess.run([LMS, *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=t)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modello", default="google/gemma-4-12b")
    ap.add_argument("--porta", type=int, default=5000)
    a = ap.parse_args()
    p = a.porta

    if caricati(p) is None:
        if os.path.exists(LMS):
            print("BIONIC: avvio il server ...")
            lms("server", "start", "-p", str(p), t=60)
        for i in range(30):
            if caricati(p) is not None:
                break
            if i == 3 and APP and os.path.exists(APP):
                print("BIONIC: accendo l'app ...")
                if os.name == "nt":
                    subprocess.Popen([APP], creationflags=0x00000008)      # DETACHED_PROCESS
                else:
                    subprocess.Popen([APP], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if i == 10 and os.path.exists(LMS):
                lms("server", "start", "-p", str(p), t=60)
            time.sleep(2)
        else:
            print("BIONIC: il server non parte (accendi l'app e avvia il server sulla porta %d)" % p)
            return 1

    ok = caricati(p)
    if not ok:
        print(f"BIONIC: carico {a.modello} (ci vuole mezzo minuto) ...")
        r = lms("load", a.modello, "-y", "-c", "8192", "--gpu", "max")
        ok = caricati(p)
        if not ok:
            print("BIONIC: caricamento fallito:", (r.stdout + r.stderr).strip()[-300:])
            return 1
    print("BIONIC pronto:", ", ".join(ok))
    return 0


if __name__ == "__main__":
    sys.exit(main())

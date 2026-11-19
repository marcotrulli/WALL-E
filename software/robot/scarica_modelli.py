#!/usr/bin/env python3
"""Scarica i modelli di visione e voce che il PC usa, nella cartella dati (D:\\WALL-E sul PC di casa, ~/WALL-E-dati su Linux;
WALLE_DATI_BASE la cambia). Non sono su GitHub perche' sono pesanti (circa 1-2 GB in tutto).
    python scarica_modelli.py            # quelli usati di default
    python scarica_modelli.py --tutti    # anche le taglie per le prove (yolo26s/m, profondita' metrica base/large)
Ogni modello gia' presente viene saltato."""
import argparse
import os
import shutil
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from common import cartella_dati  # noqa: E402

MODELLI = cartella_dati("modelli")
os.environ.setdefault("HF_HOME", cartella_dati("hf"))

ZOO = "https://github.com/opencv/opencv_zoo/raw/main/models/"
VOLTI = {"face_detection_yunet_2023mar.onnx": ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx",
         "face_recognition_sface_2021dec.onnx": ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx"}
YOLO_BASE = ["yolo26n.pt", "yolo26l.pt", "yolo26n-depth.pt"]
YOLO_TUTTI = ["yolo26s.pt", "yolo26m.pt", "yolo26s-depth.pt", "yolo26m-depth.pt"]
HF_BASE = ["depth-anything/Depth-Anything-V2-Small-hf"]
HF_TUTTI = ["depth-anything/Depth-Anything-V2-Metric-Indoor-Small-hf", "depth-anything/Depth-Anything-V2-Metric-Indoor-Base-hf",
            "depth-anything/Depth-Anything-V2-Metric-Indoor-Large-hf"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tutti", action="store_true")
    ap.add_argument("--whisper", default="large-v3-turbo", help="modello Whisper per la voce ('' per saltarlo)")
    a = ap.parse_args()
    os.makedirs(MODELLI, exist_ok=True)
    print("cartella modelli:", MODELLI, "\ncartella HuggingFace:", os.environ["HF_HOME"])
    errori = []

    for nome, url in VOLTI.items():
        dst = os.path.join(MODELLI, nome)
        if os.path.exists(dst):
            continue
        print("scarico", nome)
        try:
            urllib.request.urlretrieve(url, dst + ".part")
            os.replace(dst + ".part", dst)
        except Exception as ex:
            errori.append(f"{nome}: {ex}")

    try:
        from ultralytics import YOLO
        for nome in YOLO_BASE + (YOLO_TUTTI if a.tutti else []):
            dst = os.path.join(MODELLI, nome)
            if os.path.exists(dst):
                continue
            print("scarico", nome)
            vecchia = os.getcwd()
            try:
                os.chdir(MODELLI)                     # ultralytics scarica i pesi nella cartella corrente
                YOLO(nome)
                if not os.path.exists(dst) and os.path.exists(os.path.join(vecchia, nome)):
                    shutil.move(os.path.join(vecchia, nome), dst)
            except Exception as ex:
                errori.append(f"{nome}: {ex}")
            finally:
                os.chdir(vecchia)
    except ImportError:
        errori.append("ultralytics non installato (pip install ultralytics)")

    try:
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation
        for nome in HF_BASE + (HF_TUTTI if a.tutti else []):
            print("controllo", nome)
            try:
                AutoImageProcessor.from_pretrained(nome)
                AutoModelForDepthEstimation.from_pretrained(nome)
            except Exception as ex:
                errori.append(f"{nome}: {ex}")
    except ImportError:
        errori.append("transformers non installato (pip install transformers)")

    if a.whisper:
        try:
            from faster_whisper import WhisperModel
            print("controllo Whisper", a.whisper)
            WhisperModel(a.whisper, device="cpu", compute_type="int8")
        except Exception as ex:
            errori.append(f"whisper {a.whisper}: {ex}")

    if errori:
        print("\nNON scaricati:\n  " + "\n  ".join(errori))
        return 1
    print("\nTutti i modelli sono a posto.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

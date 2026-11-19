"""VOLTI: trova i volti in un fotogramma e ne ricava un'IMPRONTA numerica (embedding SFace da 128 valori). Non salva foto.

  YuNet (face_detection_yunet_2023mar.onnx, 0,2 MB)  trova i volti e i 5 punti (occhi, naso, bocca)
  SFace (face_recognition_sface_2021dec.onnx, 37 MB) allinea il volto e ne fa l'impronta; due volti della STESSA persona hanno coseno
                                                     ~0,65-0,95 (meno se sfocati o di profilo), persone DIVERSE ~0,0-0,25.
Entrambi sono i modelli ufficiali di OpenCV Zoo (Apache 2.0), in D:\\WALL-E\\modelli (si leggono con cv2.FaceDetectorYN / FaceRecognizerSF).
Se i file mancano, `Volti().disponibile` e' False e il robot semplicemente non riconosce volti.

    v = Volti()
    for f in v.trova(img_bgr):            # f = {"box": (x, y, w, h), "score": 0.93, "emb": array(128), "nitidezza": 85.0, "ok": True}
        print(f["box"], f["ok"])           # ok = abbastanza grande, nitido e sicuro per riconoscere/imparare
"""
import os
import threading

import numpy as np

try:
    from common import cartella_dati
except ImportError:                                  # modulo usato da fuori della cartella robot
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from common import cartella_dati

MODELLI = os.environ.get("WALLE_MODELLI", cartella_dati("modelli"))
YUNET = "face_detection_yunet_2023mar.onnx"
SFACE = "face_recognition_sface_2021dec.onnx"
# soglie (la camera del Pi e' 640x480 e spesso mossa: volti piccoli e sfocati)
SCORE_MIN = 0.70            # sotto, non e' un volto
SCORE_OK = 0.75             # per usarlo nel riconoscimento
LATO_MIN = 48               # pixel del volto
NITIDEZZA_MIN = 35.0        # varianza del Laplaciano sul volto: sotto = sfocato dal movimento
SCORE_IMPARA = 0.80         # per IMPARARE un volto nuovo (piu' severo)
LATO_IMPARA = 60


class Volti:
    def __init__(self, cartella=None):
        self.lock = threading.Lock()
        self.det = self.rec = None
        self.errore = ""
        c = cartella or MODELLI
        p1, p2 = os.path.join(c, YUNET), os.path.join(c, SFACE)
        if not (os.path.exists(p1) and os.path.exists(p2)):
            self.errore = f"mancano {YUNET} o {SFACE} in {c}"
            return
        try:
            import cv2
            self.cv2 = cv2
            self.det = cv2.FaceDetectorYN.create(p1, "", (320, 320), SCORE_MIN, 0.3, 20)
            self.rec = cv2.FaceRecognizerSF.create(p2, "")
        except Exception as ex:
            self.det = self.rec = None
            self.errore = f"modelli non caricati: {ex!r}"

    @property
    def disponibile(self):
        return self.det is not None and self.rec is not None

    def trova(self, img, con_impronta=True):
        """Volti nel fotogramma BGR, dal piu' grande al piu' piccolo. Un errore del modello da' una lista vuota (mai un'eccezione)."""
        if not self.disponibile or img is None or img.size == 0:
            return []
        cv2 = self.cv2
        h, w = img.shape[:2]
        try:
            with self.lock:
                self.det.setInputSize((w, h))
                _, righe = self.det.detect(img)
                out = []
                for r in ([] if righe is None else righe):
                    x, y, bw, bh = (int(round(float(v))) for v in r[:4])
                    score = float(r[14])
                    if bw <= 0 or bh <= 0:
                        continue
                    x0, y0 = max(0, x), max(0, y)
                    crop = img[y0:max(y0 + 1, y + bh), x0:max(x0 + 1, x + bw)]
                    nit = 0.0
                    if crop.size:
                        grigio = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                        nit = float(cv2.Laplacian(grigio, cv2.CV_64F).var())
                    f = {"box": (x, y, bw, bh), "score": score, "nitidezza": nit, "emb": None,
                         "ok": score >= SCORE_OK and min(bw, bh) >= LATO_MIN and nit >= NITIDEZZA_MIN,
                         "impara": score >= SCORE_IMPARA and min(bw, bh) >= LATO_IMPARA and nit >= NITIDEZZA_MIN}
                    if con_impronta and f["ok"]:
                        e = self.rec.feature(self.rec.alignCrop(img, r)).reshape(-1).astype(np.float32)
                        n = float(np.linalg.norm(e))
                        f["emb"] = e / n if n > 0 else None
                        f["ok"] = f["emb"] is not None
                    out.append(f)
            out.sort(key=lambda f: -f["box"][2] * f["box"][3])
            return out
        except Exception as ex:
            self.errore = f"errore nel rilevamento: {ex!r}"
            return []


def somiglianza(a, b):
    """Coseno tra due impronte."""
    a, b = np.asarray(a, dtype=np.float32).reshape(-1), np.asarray(b, dtype=np.float32).reshape(-1)
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    return float(a @ b / (na * nb)) if na > 0 and nb > 0 else 0.0

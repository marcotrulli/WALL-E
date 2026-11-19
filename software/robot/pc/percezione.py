"""Lato PC: PERCEZIONE VELOCE - analizza OGNI fotogramma della camera del Pi (flusso continuo, non foto ogni tot).

  video MJPEG del Pi -> YOLO26n (oggetti/persone) + modello di profondita' -> SCENA (decine di volte al secondo)

La scena e' piccola e veloce da usare (per il pilota, per l'app e, riassunta, per l'LLM regista):
  {"t": 1763373000.1, "fps": 14.8, "ms": {"yolo": 6, "prof": 9},
   "oggetti": [{"classe": "person", "conf": 0.91, "box": [x0,y0,x1,y1] (0-1), "dist": 1.4, "lato": "sinistra"}],
   "persone": 1,
   "settori": {"sinistra": 2.3, "centro": 0.6, "destra": 1.8},   # distanza (m o relativa) dell'ostacolo piu' vicino
   "ostacolo_vicino": true, "direzione_libera": "sinistra",
   "profondita": <array 48x64, piu' grande = piu' lontano>}

Modelli di profondita' (scelta in costruzione):
  "yolo-n" / "yolo-s"  YOLO26 depth (valori circa in metri)        -> soglie in metri
  "da2-small"          Depth Anything V2 Small (relativa)           -> normalizzata 0-1 (1 = lontano)
Tutto su GPU in fp16 se disponibile. Modelli in D:\\WALL-E\\modelli e D:\\WALL-E\\hf (il disco C: e' quasi pieno; D: e' un SSD, E: e' un HDD meccanico da evitare).
"""
import os
import threading
import time
import urllib.request

import numpy as np

try:
    from common import cartella_dati
except ImportError:                                  # modulo usato da fuori della cartella robot
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from common import cartella_dati

MODEL_DIR = os.environ.get("WALLE_MODELLI", cartella_dati("modelli"))
os.environ.setdefault("HF_HOME", cartella_dati("hf"))
if os.path.isdir(os.path.join(os.environ["HF_HOME"], "hub", "models--depth-anything--Depth-Anything-V2-Small-hf")):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")        # modello gia' scaricato: niente richieste a internet
os.environ.setdefault("YOLO_VERBOSE", "False")
SOI, EOI = b"\xff\xd8", b"\xff\xd9"
SECTORS = ("sinistra", "centro", "destra")
# parti di un oggetto, come frazione dell'altezza del riquadro (dall'alto): per le persone la percezione calcola anche la distanza di ognuna
PARTI = {"tutto": (0.0, 1.0), "testa": (0.0, 0.22), "busto": (0.22, 0.58), "gambe": (0.55, 1.0), "alto": (0.0, 0.45), "basso": (0.55, 1.0)}


class MjpegReader:
    """Legge lo stream MJPEG e tiene SOLO l'ultimo fotogramma (se l'analisi e' piu' lenta, salta i vecchi)."""

    def __init__(self, url):
        self.url, self.jpg, self.n, self.err = url, None, 0, ""
        self.alive = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while self.alive:
            try:
                r = urllib.request.urlopen(self.url, timeout=5)
                buf = b""
                while self.alive:
                    chunk = r.read1(65536)
                    if not chunk:
                        break
                    buf += chunk
                    while True:
                        s = buf.find(SOI)
                        e = buf.find(EOI, s + 2) if s >= 0 else -1
                        if s < 0 or e < 0:
                            if s < 0:
                                buf = b""
                            break
                        self.jpg, self.n = buf[s:e + 2], self.n + 1
                        buf = buf[e + 2:]
            except Exception as ex:
                self.err = str(ex)[:80]
                time.sleep(1)

    def stop(self):
        self.alive = False


class Percezione:
    def __init__(self, profondita="fusione", device=None, soglia_vicino=None, imgsz=480, prof_lato=364, max_fps=12,
                 carico_costante=None, detector=None):
        """imgsz: lato per YOLO (480 = piu' leggero di 640, stessa qualita' per oggetti vicini);
        prof_lato: lato per Depth Anything (364 invece di 518: meta' calcolo);
        max_fps: tetto di analisi (il pilota ne usa ~10): lascia GPU libera all'LLM e la tiene stabile."""
        self.prof_lato = prof_lato
        self.max_fps = max_fps
        # CARICO COSTANTE sulla GPU: l'analisi a raffiche faceva "cliccare" l'alimentatore (Corsair RM850e). Un riempimento
        # leggero (~45 W) tiene la GPU sempre occupata e la potenza resta una retta. Livello 0-1 (0.15 consigliato);
        # variabile d'ambiente WALLE_CARICO_COSTANTE per cambiarlo, -1 per spegnerlo.
        if carico_costante is None:
            carico_costante = float(os.environ.get("WALLE_CARICO_COSTANTE", "0.15"))
        self.carico_costante = carico_costante if carico_costante >= 0 else None
        self.fill = None
        import torch
        from ultralytics import YOLO
        self.torch = torch
        self.device = device or ("cuda:0" if torch.cuda.is_available() else "cpu")
        self.half = self.device.startswith("cuda")
        self.imgsz = imgsz
        # rilevatore: yolo26l (9 ms, nel bench del 19/11 sulla camera vera era l'unico senza falsi riquadri); se manca il file, il piccolo
        det_nome = detector or os.environ.get("WALLE_DETECTOR", "yolo26l.pt")
        if not os.path.exists(os.path.join(MODEL_DIR, det_nome)):
            print(f"[percezione] rilevatore {det_nome} non trovato in {MODEL_DIR}: uso yolo26n.pt", flush=True)
            det_nome = "yolo26n.pt"
        self.det_nome = det_nome
        self.det = YOLO(os.path.join(MODEL_DIR, det_nome))
        self._hist = []                                  # ultimi fotogrammi di oggetti (per il filtro anti-sfarfallio)
        profondita = os.environ.get("WALLE_PROFONDITA", profondita)
        self.kind = profondita
        if profondita.startswith("metric-"):
            # Depth Anything V2 Metric-Indoor: da' direttamente i METRI (piccolo/base/large). Nessun adattamento con YOLO depth.
            from transformers import AutoModelForDepthEstimation
            taglia = profondita.split("-", 1)[1].capitalize()
            self.da = AutoModelForDepthEstimation.from_pretrained(
                f"depth-anything/Depth-Anything-V2-Metric-Indoor-{taglia}-hf",
                dtype=torch.float16 if self.half else torch.float32).to(self.device).eval()
            self.metric = True
            self.near = soglia_vicino or 0.8
        elif profondita.startswith("yolo"):
            self.dep = YOLO(os.path.join(MODEL_DIR, f"yolo26{profondita[-1]}-depth.pt"))
            self.metric = True
            self.near = soglia_vicino or 0.8           # metri: piu' vicino di cosi' = ostacolo
        elif profondita in ("da2-small", "fusione"):
            from transformers import AutoImageProcessor, AutoModelForDepthEstimation
            name = "depth-anything/Depth-Anything-V2-Small-hf"
            self.da_proc = AutoImageProcessor.from_pretrained(name)
            if prof_lato:                                # risoluzione ridotta (multipla di 14 per il ViT)
                lato = max(14, prof_lato // 14 * 14)
                self.da_proc.size = {"height": lato, "width": lato}
            self.da = AutoModelForDepthEstimation.from_pretrained(name, dtype=torch.float16 if self.half else torch.float32).to(self.device).eval()
            self.metric = False
            self.near = soglia_vicino or 0.25          # relativa 0-1 (0 = vicinissimo)
            if profondita == "fusione":                # forma da Depth Anything, scala in metri da YOLO depth
                self.dep = YOLO(os.path.join(MODEL_DIR, "yolo26n-depth.pt"))
                self.metric = True
                self.near = soglia_vicino or 0.8
        else:
            self.dep = None
            self.metric = True
            self.near = 0
        self.scene = None
        self.scene_extra = {}                            # scene delle altre camere (busto...): {nome: scena}, piu' rade di quella principale
        self.extra = {}                                  # lettori delle altre camere: {nome: MjpegReader}, lo riempie chi usa la percezione (anche mentre gira)
        self.nome_camera = "testa"
        self._hist_extra = {}
        self._ultimo_n = {}
        self.lock = threading.Lock()
        self._times = []

    # ------------------------------------------------------------------ modelli
    def _yolo(self, model, img):
        return model.predict(img, device=self.device, half=self.half, imgsz=self.imgsz, verbose=False)[0]

    MAP_HW = (120, 160)          # mappe di profondita' piccole: bastano per settori e distanze, molto piu' veloci

    def _small(self, t):
        """tensore HxW sulla GPU -> numpy MAP_HW (ridotto SULLA GPU prima del trasferimento)."""
        t = t.float()[None, None]
        return self.torch.nn.functional.interpolate(t, size=self.MAP_HW, mode="area")[0, 0].cpu().numpy()

    def _da_input(self, img_bgr):
        """Preparazione per Depth Anything direttamente sulla GPU (niente PIL): resize, RGB, normalizzazione."""
        torch = self.torch
        if not hasattr(self, "_da_mean"):
            dt = torch.float16 if self.half else torch.float32
            self._da_mean = torch.tensor([0.485, 0.456, 0.406], device=self.device, dtype=dt).view(1, 3, 1, 1)
            self._da_std = torch.tensor([0.229, 0.224, 0.225], device=self.device, dtype=dt).view(1, 3, 1, 1)
        lato = max(14, (self.prof_lato or 518) // 14 * 14)
        x = torch.from_numpy(img_bgr).to(self.device, non_blocking=True)          # HxWx3 uint8 BGR
        x = x[:, :, [2, 1, 0]].permute(2, 0, 1)[None].to(self._da_mean.dtype) / 255.0
        x = torch.nn.functional.interpolate(x, size=(lato, lato * 4 // 3 // 14 * 14), mode="bilinear", align_corners=False)
        return (x - self._da_mean) / self._da_std

    def depth_map(self, img_bgr):
        """Mappa di profondita' MAP_HW, PIU' GRANDE = PIU' LONTANO (metri per YOLO/fusione, 0-1 per Depth Anything)."""
        if self.kind.startswith("yolo"):
            return self._small(self._yolo(self.dep, img_bgr).depth.data)
        torch = self.torch
        if self.kind.startswith("metric-"):              # metri diretti (grande = lontano), mai 0 o negativi
            with torch.inference_mode():
                m = self.da(pixel_values=self._da_input(img_bgr)).predicted_depth[0]
            return np.clip(self._small(m), 0.05, 50.0)
        with torch.inference_mode():
            out = self.da(pixel_values=self._da_input(img_bgr)).predicted_depth   # relativa inversa: grande = vicino
            inv = self._small(out[0])
        if self.kind == "fusione":
            # YOLO depth da' i metri (ma sfocati), Depth Anything la forma (relativa inversa). Adatto
            # 1/metri ~ a*inv + b sui punti del fotogramma e ottengo una mappa nitida in metri.
            metric = self._small(self._yolo(self.dep, img_bgr).depth.data)
            ys = np.random.default_rng(0).integers(0, inv.size, 3000)
            x, y = inv.ravel()[ys], 1.0 / np.clip(metric.ravel()[ys], 0.1, 50)
            a, b = np.polyfit(x, y, 1)
            if a <= 0:                                  # adattamento non sensato: tengo YOLO
                return metric
            return 1.0 / np.clip(a * inv + b, 1 / 50, 10)
        lo, hi = np.percentile(inv, 2), np.percentile(inv, 98)
        return 1.0 - np.clip((inv - lo) / max(1e-6, hi - lo), 0, 1)  # 0 = vicinissimo, 1 = lontano

    # ------------------------------------------------------------------ filtro anti-sfarfallio
    @staticmethod
    def _iou(a, b):
        ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        inter = ix * iy
        u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / u if u > 0 else 0.0

    def _stabilizza(self, objs, n_storia=4):
        """Un oggetto vero compare in fotogrammi consecutivi, un falso riquadro spesso per un attimo solo. Tengo un oggetto se:
        ha confidenza alta (>= 0.75), oppure e' una PERSONA con conf >= 0.5 (la sicurezza non aspetta), oppure la stessa classe
        nello stesso posto (IoU > 0.3) era gia' in almeno 2 degli ultimi 4 fotogrammi. Le distanze dei settori (ostacoli) NON passano di qui."""
        tenuti = []
        for o in objs:
            visti = sum(1 for f in self._hist
                        if any(p["classe"] == o["classe"] and self._iou(p["box"], o["box"]) > 0.3 for p in f))
            if o["conf"] >= 0.75 or (o["classe"] == "person" and o["conf"] >= 0.5) or visti >= 2:
                tenuti.append(o)
        self._hist = (self._hist + [objs])[-n_storia:]      # la storia contiene TUTTI i riquadri grezzi, non solo i tenuti
        return tenuti

    # ------------------------------------------------------------------ analisi di un fotogramma
    def analyze(self, img_bgr):
        H, W = img_bgr.shape[:2]
        t0 = time.perf_counter()
        r = self._yolo(self.det, img_bgr)
        t1 = time.perf_counter()
        depth = self.depth_map(img_bgr) if (self.kind and self.kind != "nessuna") else None
        t2 = time.perf_counter()
        objs = []
        for b in r.boxes:
            x0, y0, x1, y1 = (float(v) for v in b.xyxy[0].tolist())
            cls = r.names[int(b.cls)]
            o = {"classe": cls, "conf": round(float(b.conf), 2),
                 "box": [round(x0 / W, 3), round(y0 / H, 3), round(x1 / W, 3), round(y1 / H, 3)],
                 "lato": SECTORS[min(2, int(((x0 + x1) / 2) / W * 3))]}
            if depth is not None:                           # la mappa e' piccola: coordinate in proporzione
                h, w = depth.shape
                r0, r1 = int(y0 / H * h), max(int(y0 / H * h) + 1, int(y1 / H * h))
                c0, c1 = int(x0 / W * w), max(int(x0 / W * w) + 1, int(x1 / W * w))
                o["dist"] = round(float(np.percentile(depth[r0:r1, c0:c1], 20)), 2)
                if cls == "person":                         # testa, busto e GAMBE: distanza di ogni parte (YOLO da' solo il riquadro intero)
                    o["parti"] = {}
                    for nome in ("testa", "busto", "gambe"):
                        fa, fb = PARTI[nome]
                        ya, yb = y0 + (y1 - y0) * fa, y0 + (y1 - y0) * fb
                        pr0 = min(h - 1, int(ya / H * h))
                        pr1 = max(pr0 + 1, int(yb / H * h))
                        o["parti"][nome] = {"box": [round(x0 / W, 3), round(ya / H, 3), round(x1 / W, 3), round(yb / H, 3)],
                                            "dist": round(float(np.percentile(depth[pr0:pr1, c0:c1], 20)), 2)}
            objs.append(o)
        objs = self._stabilizza(objs)
        sectors, free, near = {}, "nessuna", False
        small = None
        if depth is not None:
            h, w = depth.shape
            band = depth[int(h * 0.45):, :]                 # meta' bassa: pavimento e ostacoli davanti al robot
            for i, s in enumerate(SECTORS):
                part = band[:, i * w // 3:(i + 1) * w // 3]
                v = float(np.percentile(part, 5))                      # il punto (quasi) piu' vicino del settore
                sectors[s] = round(v, 2) if np.isfinite(v) else 0.0    # NaN/inf = non so: conta come ostacolo, mai come via libera
            near = sectors["centro"] < self.near
            best = max(SECTORS, key=lambda s: sectors[s] + (0.05 if s == "centro" else 0))
            free = best if sectors[best] >= self.near else "nessuna"
            small = depth[np.linspace(0, h - 1, 48).astype(int)][:, np.linspace(0, w - 1, 64).astype(int)]
        ms = {"yolo": round((t1 - t0) * 1000, 1), "prof": round((t2 - t1) * 1000, 1)}
        return {"t": time.time(), "ms": ms, "oggetti": objs, "persone": sum(1 for o in objs if o["classe"] == "person"),
                "settori": sectors, "ostacolo_vicino": near, "direzione_libera": free, "metrica": self.metric,
                "soglia": self.near, "profondita": small}

    # ------------------------------------------------------------------ ciclo continuo
    def run(self, reader, on_scene=None, stop_event=None, extra=None, nome="testa"):
        """Analizza in continuo l'ultimo fotogramma disponibile. Chiama on_scene(scena) a ogni risultato.
        extra = {nome: lettore} delle ALTRE camere (dizionario vivo: si possono aggiungere o togliere mentre gira); si analizza un loro fotogramma ogni 3
        della camera principale, e le scene finiscono in self.scene_extra. Senza extra e' identica a prima."""
        import cv2
        import contextlib
        if extra is not None:
            self.extra = extra
        self.nome_camera = nome
        last, t_last = -1, 0.0
        period = 1.0 / self.max_fps if self.max_fps else 0
        if self.carico_costante is not None and self.half and self.fill is None:
            from pc.carico_costante import CaricoCostante
            self.fill = CaricoCostante(self.torch, self.device, self.carico_costante)
            self.fill.start()
        try:
            self._ciclo(reader, on_scene, stop_event, cv2, last, t_last, period,
                        self.fill.priorita if self.fill else contextlib.nullcontext)
        finally:
            if self.fill:
                self.fill.stop()
                self.fill = None

    def _ciclo(self, reader, on_scene, stop_event, cv2, last, t_last, period, prio):
        while not (stop_event and stop_event.is_set()):
            if reader.jpg is None or reader.n == last:
                time.sleep(0.003)
                continue
            wait = period - (time.perf_counter() - t_last)
            if wait > 0:                                 # tetto di fps: GPU libera per l'LLM
                time.sleep(wait)
            t_last = time.perf_counter()
            last = reader.n
            img = cv2.imdecode(np.frombuffer(reader.jpg, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            try:
                if not getattr(self, "_warm_thread", False):     # il primo fotogramma in un thread nuovo costa ~1 s
                    with prio():
                        self.analyze(img)                          # (avvio CUDA nel thread): lo scarto
                    self._warm_thread = True
                with prio():
                    sc = self.analyze(img)
            except Exception as ex:
                # prima UN errore (es. memoria GPU esaurita) ammazzava il thread in silenzio e la scena restava ferma: il regista continuava a
                # leggere oggetti vecchi come se fossero attuali. Ora si segnala (una volta ogni 10 s) e si riprova col fotogramma dopo.
                if time.time() - getattr(self, "_ultimo_errore_t", 0) > 10:
                    self._ultimo_errore_t = time.time()
                    print(f"[percezione] errore sul fotogramma ({ex!r}): riprovo", flush=True)
                time.sleep(0.2)
                continue
            now = time.time()
            self._times = [t for t in self._times if now - t < 2.0] + [now]
            sc["fps"] = round(len(self._times) / 2.0, 1)
            sc["frame"] = last
            sc["camera"] = self.nome_camera
            with self.lock:
                self.scene = sc
            if on_scene:
                on_scene(sc)
            self._giro = getattr(self, "_giro", 0) + 1
            if self.extra and self._giro % 3 == 0:
                self._analizza_extra(cv2, prio)
            elif not self.extra and self.scene_extra:
                self.scene_extra.clear()

    def analizza_cam(self, nome, img):
        """Analisi di un fotogramma di un'altra camera, con la SUA storia per il filtro anti-sfarfallio (non si mescola con quella della principale)."""
        salva = self._hist
        self._hist = self._hist_extra.setdefault(nome, [])
        try:
            sc = self.analyze(img)
        finally:
            self._hist_extra[nome] = self._hist
            self._hist = salva
        sc["camera"] = nome
        return sc

    def _analizza_extra(self, cv2, prio):
        for nome in [n for n in self.scene_extra if n not in self.extra]:
            self.scene_extra.pop(nome, None)                # la camera e' stata spenta: la sua ultima scena non e' piu' vera
            self._hist_extra.pop(nome, None)
        for nome, rd in list(self.extra.items()):
            if rd is None or rd.jpg is None or rd.n == self._ultimo_n.get(nome):
                continue
            self._ultimo_n[nome] = rd.n
            img = cv2.imdecode(np.frombuffer(rd.jpg, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                continue
            try:
                with prio():
                    sc = self.analizza_cam(nome, img)
            except Exception as ex:
                if time.time() - getattr(self, "_ultimo_errore_x", 0) > 10:
                    self._ultimo_errore_x = time.time()
                    print(f"[percezione] errore sulla camera {nome} ({ex!r})", flush=True)
                continue
            with self.lock:
                self.scene_extra[nome] = sc

    def summary_text(self, sc=None):
        """Riassunto in una riga per l'LLM regista."""
        sc = sc or self.scene
        if not sc:
            return "visione: nessun dato"
        if time.time() - sc.get("t", 0) > 2.0:                  # scena vecchia: meglio dirlo che farla passare per attuale
            return "visione: nessun dato recente (camera o modello non rispondono)"
        unit = "m" if sc["metrica"] else ""
        objs = ", ".join(f"{o['classe']} a {o['lato']}" + (f" ({o['dist']}{unit})" if "dist" in o else "")
                         for o in sorted(sc["oggetti"], key=lambda o: -o["conf"])[:6]) or "niente di riconosciuto"
        sec = ", ".join(f"{k} {v}{unit}" for k, v in sc["settori"].items())
        base = (f"visione continua: {objs}; persone {sc['persone']}; spazio libero per settore: {sec}; "
                f"ostacolo vicino davanti: {'si' if sc['ostacolo_vicino'] else 'no'}; direzione libera: {sc['direzione_libera']}")
        extra = []
        for nome, e in list(self.scene_extra.items()):          # le altre camere (busto...): solo cosa vedono, in breve
            if time.time() - e.get("t", 0) <= 3.0:
                o = ", ".join(f"{x['classe']} a {x['lato']}" for x in sorted(e["oggetti"], key=lambda x: -x["conf"])[:4]) or "niente di riconosciuto"
                extra.append(f"camera {nome}: {o}; persone {e['persone']}")
        return base + (" | " + " | ".join(extra) if extra else "")

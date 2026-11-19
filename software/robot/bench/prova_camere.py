"""Prova del supporto a DUE (o piu') camere, sul PC e con camere "finte" (immagini generate): config, Pi (processo camera, programma principale, comando
'camera'), PC (Camere, percezione su piu' camere, volti su piu' camere).     python bench\\prova_camere.py [-v]"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import numpy as np  # noqa: E402

import common  # noqa: E402
from pc.camere import Camere  # noqa: E402

VERBOSE = "-v" in sys.argv
ko = 0


def verifica(nome, cond, extra=""):
    global ko
    ko += not cond
    if VERBOSE or not cond:
        print(("OK  " if cond else "ERR ") + nome + (f"   [{extra}]" if extra not in ("", None) and not cond else ""))


def attendi(cond, s=10.0):
    t = time.time()
    while time.time() - t < s:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def prendi(porta, risorsa="snapshot.jpg", timeout=10):
    return urllib.request.urlopen(f"http://127.0.0.1:{porta}/{risorsa}", timeout=timeout).read()


cfg0 = json.load(open(os.path.join(ROOT, "config", "robot.json"), encoding="utf-8"))

# ===================================================================================================== configurazione (common.camere)
c = common.camere(cfg0)
verifica("senza 'camere': c'e' solo 'testa' con le impostazioni di sempre (porta 8080, csi)", list(c) == ["testa"] and c["testa"]["porta"] == 8080 and c["testa"]["sorgente"] == "csi"
         and c["testa"]["larghezza"] == cfg0["camera"]["larghezza"] and c["testa"]["attiva"] is True, c)
cfg2 = copy.deepcopy(cfg0)
cfg2["camere"] = {"testa": {"sorgente": "csi"}, "busto": {"sorgente": "usb", "dispositivo": "/dev/video2", "fps": 10, "descrizione": "nel busto"}}
c = common.camere(cfg2)
verifica("due camere: ordine, porte 8080/8081, la seconda spenta di partenza", list(c) == ["testa", "busto"] and c["testa"]["porta"] == 8080 and c["busto"]["porta"] == 8081
         and c["testa"]["attiva"] is True and c["busto"]["attiva"] is False, {k: (v["porta"], v["attiva"]) for k, v in c.items()})
verifica("la camera eredita le impostazioni generali e le sue vincono", c["busto"]["qualita"] == cfg0["camera"]["qualita"] and c["busto"]["fps"] == 10 and c["busto"]["dispositivo"] == "/dev/video2"
         and c["busto"]["nome"] == "busto")
cfg2["camere"]["busto"]["attiva"] = True
verifica("'attiva': true esplicito vale", common.camere(cfg2)["busto"]["attiva"] is True)
cfg3 = copy.deepcopy(cfg0)
cfg3["camere"] = {"a": {"porta": 9000}, "b": {"porta": 9000}, "_nota": "commento", "c": {"sorgente": "boh"}, "d": 5}
c = common.camere(cfg3)
verifica("porte uguali: la seconda viene spostata; chiavi '_' e valori strani ignorati; sorgente sconosciuta = csi",
         list(c) == ["a", "b", "c"] and len({v["porta"] for v in c.values()}) == 3 and c["c"]["sorgente"] == "csi", {k: v["porta"] for k, v in c.items()})
verifica("'camere' vuota = come se non ci fosse", list(common.camere(dict(cfg0, camere={}))) == ["testa"])
verifica("config senza nemmeno 'camera': non solleva", list(common.camere({})) == ["testa"])

# ===================================================================================================== comando della camera USB (senza webcam)
import pi.camera as PC  # noqa: E402

usb = common.camere(dict(cfg2, camere={"busto": {"sorgente": "usb", "dispositivo": "/dev/video2", "fps": 10, "larghezza": 640, "altezza": 480, "attiva": True}}))["busto"]
verifica("USB: dispositivo indicato = quello; 'auto' o mancante = si cerca (e non e' mai /dev/video0, che e' la camera CSI)", PC.dispositivo_usb(usb) == "/dev/video2"
         and PC.dispositivo_usb(dict(usb, dispositivo="auto")) != "/dev/video0" and PC.dispositivo_usb({}) != "/dev/video0")
cmd = PC.comando(usb)
if cmd is None:
    print("(ffmpeg non c'e' su questo PC: salto i controlli del comando USB)")
else:
    verifica("USB: MJPEG diretto, nessuna ricodifica", "-input_format" in cmd and "copy" in cmd and "/dev/video2" in cmd and "640x480" in cmd, cmd)
    verifica("USB: se la webcam non fa MJPEG, si ricodifica", "mjpeg" in PC.comando(usb, ricodifica=True) and "copy" not in PC.comando(usb, ricodifica=True))
    verifica("USB: la rotazione richiede la ricodifica e un filtro", "-vf" in PC.comando(dict(usb, rotazione=180)) and "hflip,vflip" in PC.comando(dict(usb, rotazione=180))
             and "copy" not in PC.comando(dict(usb, rotazione=180)))

# ===================================================================================================== processi camera "finti" (due porte)
tmp = tempfile.mkdtemp()
conf = os.path.join(tmp, "robot.json")
cfgf = copy.deepcopy(cfg0)
cfgf["camera"].update(inattiva_s=1, fps=8, larghezza=320, altezza=240)
cfgf["camere"] = {"testa": {"sorgente": "finta", "porta": 18080, "attiva": True}, "busto": {"sorgente": "finta", "porta": 18081, "attiva": False}}
json.dump(cfgf, open(conf, "w", encoding="utf-8"))
env = dict(os.environ, WALLE_CONFIG=conf, PYTHONIOENCODING="utf-8")
procs = []


def lancia(*a):
    p = subprocess.Popen([sys.executable, *a], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(p)
    return p


def uccidi(p):
    if p.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True) if os.name == "nt" else p.kill()


try:
    from PIL import Image
    import io
    lancia("-m", "pi.camera", "testa")
    lancia("-m", "pi.camera", "busto")
    verifica("camera 'testa': risponde con un JPEG valido", attendi(lambda: len(prendi(18080)) > 500), "no risposta")
    verifica("camera 'busto': risponde sulla sua porta", attendi(lambda: len(prendi(18081)) > 500), "no risposta")
    a, b = prendi(18080), prendi(18081)
    ia, ib = Image.open(io.BytesIO(a)), Image.open(io.BytesIO(b))
    verifica("i due flussi sono immagini 320x240 e DIVERSE (ognuna scrive il suo nome)", ia.size == (320, 240) and ib.size == (320, 240) and a != b, (ia.size, ib.size))
    # il flusso continuo
    r = urllib.request.urlopen("http://127.0.0.1:18081/stream", timeout=8)
    buf = b""
    t0 = time.time()
    while buf.count(b"\xff\xd8") < 6 and time.time() - t0 < 8:
        buf += r.read1(65536)
    r.close()
    verifica("/stream manda fotogrammi di continuo (>= 6 in pochi secondi)", buf.count(b"\xff\xd8") >= 6, buf.count(b"\xff\xd8"))
    verifica("camera sconosciuta: il processo esce con errore", subprocess.run([sys.executable, "-m", "pi.camera", "inesistente"], cwd=ROOT, env=env, capture_output=True, timeout=20).returncode == 2)

    # ===================================================================================================== programma principale del Pi in locale (processi veri, dispositivi simulati)
    for p in procs:
        uccidi(p)
    procs.clear()
    cfgf["camere"]["testa"]["attiva"] = True
    json.dump(cfgf, open(conf, "w", encoding="utf-8"))
    main = lancia("-m", "pi.main", "--senza-gui")
    from pc.robot_client import RobotClient
    cat = None
    eventi = []
    rc = RobotClient("ws://127.0.0.1:8765/", cfgf["pc"]["chiave"], on_event=eventi.append, log=lambda *a: None)
    for _ in range(80):
        try:
            cat = rc.connect()
            break
        except Exception:
            time.sleep(0.5)
    verifica("il Pi locale parte e l'app si collega", cat is not None)
    if cat:
        verifica("il catalogo ha le due camere con porte e stato", list(cat["camere"]) == ["testa", "busto"] and cat["camere"]["testa"]["porta"] == 18080
                 and cat["camere"]["busto"]["attiva"] is False and cat["camera_porta"] == 18080, cat.get("camere"))
        verifica("'testa' parte da sola (e' attiva)", attendi(lambda: len(prendi(18080)) > 500, 20))
        try:
            prendi(18081, timeout=3)
            busto_spenta = False
        except Exception:
            busto_spenta = True
        verifica("'busto' e' spenta: la sua porta non risponde", busto_spenta)
        n0 = len(eventi)
        ok, err = rc.send_cmd("camera", attiva=True, nome="busto")
        verifica("comando 'camera' con nome=busto accettato", ok, err)
        verifica("'busto' si accende e manda immagini", attendi(lambda: len(prendi(18081)) > 500, 20))
        verifica("evento CAMERA con nome, porta e stato arriva al PC", attendi(lambda: any(e.get("evt") == "CAMERA" and e.get("nome") == "busto" and e.get("attiva") for e in eventi[n0:]), 10),
                 [e for e in eventi if e.get("evt") == "CAMERA"][-2:])
        ok, err = rc.send_cmd("camera", attiva=False, nome="busto")
        verifica("spegnere 'busto' accettato", ok)
        time.sleep(2.5)
        try:
            prendi(18081, timeout=3)
            spenta2 = False
        except Exception:
            spenta2 = True
        verifica("'busto' spenta davvero (il processo e' stato fermato)", spenta2)
        verifica("'testa' non e' stata toccata", len(prendi(18080)) > 500)
        ok, err = rc.send_cmd("camera", attiva=True, nome="inesistente")
        verifica("camera con nome sconosciuto rifiutata", not ok and "sconosciuta" in err, (ok, err))
        ok, err = rc.send_cmd("camera", attiva=False)
        verifica("comando vecchio (senza nome) = la prima camera: spegne 'testa'", ok)
        time.sleep(2.5)
        try:
            prendi(18080, timeout=3)
            testa_spenta = False
        except Exception:
            testa_spenta = True
        verifica("'testa' spenta col comando vecchio", testa_spenta)
        ok, err = rc.send_cmd("camera", attiva=True, nome="tutte")
        verifica("nome='tutte' le accende entrambe", ok and attendi(lambda: len(prendi(18080)) > 500 and len(prendi(18081)) > 500, 25))
        ok, err = rc.send_cmd("camera", attiva=True, nome="busto", altro=1)
        verifica("campi non ammessi rifiutati come prima", not ok)
        rc.close()
except Exception as ex:
    import traceback
    traceback.print_exc()
    verifica("prova dei processi camera", False, repr(ex))
finally:
    for p in procs:
        uccidi(p)
    # i figli del programma principale (rx, loco...) vanno via con taskkill /T; per sicurezza chiudo quello che e' rimasto sulle porte di prova
    if os.name == "nt":
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'pi[.](camera|main|rx|loco|intera|debug|state_manager|potenza|pc_link)' -and $_.Name -match 'python' } "
                        "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"], capture_output=True)

# ===================================================================================================== lato PC: Camere
cat_due = {"camere": {"testa": {"porta": 8080, "attiva": True, "sorgente": "csi"}, "busto": {"porta": 8081, "attiva": False, "sorgente": "usb"}}, "camera_porta": 8080}
cm = Camere("192.168.1.188", cat_due)
verifica("Camere: nomi, principale, url, snapshot", cm.nomi() == ["testa", "busto"] and cm.principale() == "testa" and cm.url("busto") == "http://192.168.1.188:8081/stream"
         and cm.url("testa", "snapshot.jpg") == "http://192.168.1.188:8080/snapshot.jpg" and cm.altre() == ["busto"])
verifica("Camere: stato attiva dal catalogo", cm.attiva("testa") and not cm.attiva("busto"))
verifica("Camere: evento CAMERA aggiorna lo stato e ritorna il nome", cm.evento({"evt": "CAMERA", "nome": "busto", "attiva": True, "porta": 8099}) == "busto" and cm.attiva("busto")
         and cm.url("busto").endswith(":8099/stream"))
verifica("Camere: un Pi vecchio (evento senza nome) = la principale", cm.evento({"evt": "CAMERA", "attiva": False}) == "testa" and not cm.attiva("testa"))
vecchio = Camere("10.0.0.5", {"camera_porta": 8123})
verifica("Camere: catalogo vecchio (una camera sola): 'testa' alla porta di sempre", vecchio.nomi() == ["testa"] and vecchio.url() == "http://10.0.0.5:8123/stream" and vecchio.altre() == [])
verifica("Camere: catalogo vuoto non solleva", Camere("h", None).url() == "http://h:8080/stream" and Camere("h", {}).nomi() == ["testa"])
verifica("Camere: camera sconosciuta = porta della principale (niente eccezioni)", cm.porta("boh") == cm.porta("testa"))


class Lett:
    def __init__(self, url):
        self.url, self.fermo = url, False

    def stop(self):
        self.fermo = True


l1 = cm.lettore("busto", Lett)
verifica("Camere: il lettore si crea una volta sola e si ferma", cm.lettore("busto", Lett) is l1 and (cm.ferma("busto"), l1.fermo)[1] and "busto" not in cm.lettori)

# ===================================================================================================== percezione su due camere (modello vero, immagini finte)
try:
    import cv2
    import ultralytics
    from pc.percezione import Percezione
    import threading

    class Rd:
        def __init__(self, img):
            self.jpg = cv2.imencode(".jpg", img)[1].tobytes()
            self.n = 1

        def nuovo(self):
            self.n += 1

    img_persone = cv2.imread(os.path.join(os.path.dirname(ultralytics.__file__), "assets", "zidane.jpg"))
    img_vuota = np.full((480, 640, 3), 80, np.uint8)
    P = Percezione(profondita="nessuna", carico_costante=-1, max_fps=0)
    rA, rB = Rd(img_vuota), Rd(img_persone)
    extra = {}
    stop = threading.Event()
    th = threading.Thread(target=P.run, args=(rA, None, stop, extra, "testa"), daemon=True)
    th.start()

    def gira(secondi, aggiorna_b=True, finche=None):
        """Manda fotogrammi nuovi per `secondi` (o finche' `finche()` e' vero, al massimo 20 s: i modelli impiegano un po' ad avviarsi)."""
        t0 = time.time()
        while time.time() - t0 < (20 if finche else secondi):
            rA.nuovo()
            if aggiorna_b:
                rB.nuovo()
            time.sleep(0.05)
            if finche and finche():
                break
    gira(0, finche=lambda: P.scene is not None)
    gira(1.0)
    verifica("percezione: senza camere extra funziona come prima (scena della testa, niente scene extra)", P.scene is not None and P.scene["camera"] == "testa" and P.scene["persone"] == 0
             and not P.scene_extra)
    extra["busto"] = rB                                   # il busto si accende mentre la percezione gira
    gira(0, finche=lambda: "busto" in P.scene_extra)
    gira(1.0)
    verifica("percezione: la camera 'busto' aggiunta al volo viene analizzata (2 persone nell'immagine)", "busto" in P.scene_extra and P.scene_extra["busto"]["persone"] == 2
             and P.scene_extra["busto"]["camera"] == "busto", P.scene_extra.get("busto", {}).get("persone"))
    verifica("percezione: la scena principale NON e' toccata dall'altra camera (la testa vede 0 persone)", P.scene["persone"] == 0 and P.scene["camera"] == "testa")
    s = P.summary_text()
    verifica("il riassunto per l'LLM nomina la camera del busto con cosa vede", "camera busto:" in s and "person" in s and "persone 2" in s, s)
    verifica("percezione: la camera extra ha la sua storia anti-sfarfallio (separata)", "busto" in P._hist_extra and P._hist_extra["busto"] is not P._hist)
    del extra["busto"]
    gira(1.5, aggiorna_b=False)
    verifica("percezione: spenta la camera extra, la sua scena sparisce (niente cose vecchie spacciate per attuali)", "busto" not in P.scene_extra and "camera busto" not in P.summary_text())
    stop.set()
    th.join(5)
except ImportError as ex:
    print(f"(prova della percezione saltata: {ex!r})")

# ===================================================================================================== volti su due camere
from pc import persone as _pers  # noqa: E402
from pc.memoria import Memoria  # noqa: E402
from pc.presenza import Presenza  # noqa: E402

rng = np.random.default_rng(3)
V = rng.normal(size=128)


class Vf:
    disponibile = True


class Rb:
    def show(self, *a, **k):
        return True

    def esprimi(self, **k):
        return True, ""


def vol(emb, box):
    return {"box": box, "score": 0.95, "nitidezza": 90.0, "emb": emb / np.linalg.norm(emb), "ok": True, "impara": True}


_pers.STATO.update({"corrente": None, "t": 0.0, "presenti": {}})
t = {"t": 100.0}
pr = Presenza(Memoria(":memory:"), Vf(), Rb(), {}, orologio=lambda: t["t"])
pr.curiosita = False
for i in range(5):
    pr.elabora([vol(V + rng.normal(size=128) * 0.1, (300, 200, 90, 100))], t["t"], "testa")
    pr.elabora([vol(V + rng.normal(size=128) * 0.1, (300, 200, 90, 100))], t["t"], "busto")
    t["t"] += 0.4
verifica("volti: lo stesso volto nella stessa posizione su due camere = DUE tracce (una per camera)", len(pr.tracce) == 2 and {tr.cam for tr in pr.tracce} == {"testa", "busto"}, [(x.cam, x.n) for x in pr.tracce])
verifica("volti: ogni traccia ha le sue osservazioni (non si mescolano)", all(tr.n == 5 for tr in pr.tracce), [(x.cam, x.n) for x in pr.tracce])
pr.aggiungi_sorgente("busto", lambda: None, lambda: 0)
verifica("volti: aggiungi_sorgente registra la camera", "busto" in pr.sorgenti and "testa" in pr.sorgenti)
pr.togli_sorgente("busto")
verifica("volti: togli_sorgente toglie la camera e le sue tracce", "busto" not in pr.sorgenti and all(tr.cam == "testa" for tr in pr.tracce) and len(pr.tracce) == 1)
pr.elabora([], t["t"] + 10, "testa")
verifica("volti: la traccia si chiude quando il volto sparisce", not pr.tracce)

print("\nTUTTO OK" if not ko else f"\n{ko} PROBLEMI")
sys.exit(1 if ko else 0)

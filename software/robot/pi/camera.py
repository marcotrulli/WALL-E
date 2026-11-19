#!/usr/bin/env python3
"""Camera - video live di UNA camera del robot verso il PC (canale 2 del readme comunicazioni). Si lancia una volta per camera:

    python3 -m pi.camera            la prima camera della config ("testa")
    python3 -m pi.camera busto      la camera chiamata "busto"

Le camere sono in config "camere" (se manca, c'e' solo "testa" con le impostazioni di "camera", come sempre):
    "camere": {"testa":  {"sorgente": "csi", "porta": 8080, "attiva": true},
               "busto":  {"sorgente": "usb", "dispositivo": "/dev/video0", "porta": 8081, "attiva": false, "larghezza": 640, "altezza": 480, "fps": 10}}
  sorgente "csi"   la Raspberry Pi Camera sul flat (rpicam-vid)
  sorgente "usb"   una webcam USB (ffmpeg/v4l2; usa l'MJPEG gia' fatto dalla webcam quando c'e', cosi' costa quasi niente alla CPU).
                   "dispositivo": "auto" (predefinito) la cerca da sola; ATTENZIONE: sul Pi /dev/video0 e' la camera CSI, la webcam e' un altro nodo
  sorgente "finta" immagini di prova generate al volo (per provare il software senza la camera vera)
Ogni camera ha la sua porta (8080, 8081...) con:
    http://<pi>:PORTA/stream        video MJPEG (lo legge l'app del PC)
    http://<pi>:PORTA/snapshot.jpg  ultimo fotogramma (lo usa il cervello quando chiedi "cosa vedi?")
Il programma principale avvia le camere con "attiva": true, e il PC puo' accenderle/spegnerle (comando "camera", campo "nome"). Ogni camera lavora solo
mentre c'e' chi guarda (la codifica MJPEG costa meta' CPU di un Pi 3A+).
"""
import io
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from common import camere, load_config, make_log
from ws import _tara_socket

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
log = make_log("camera", "\033[94m")


class FrameBuffer:
    def __init__(self):
        self.cond = threading.Condition()
        self.frame, self.seq = None, 0

    def put(self, jpg):
        with self.cond:
            self.frame = jpg
            self.seq += 1
            self.cond.notify_all()

    def wait_next(self, last_seq, timeout=5):
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq, timeout)
            return self.frame, self.seq


FB = FrameBuffer()


class Domanda:
    """Chi guarda? La codifica MJPEG usa meta' CPU di un Pi 3A+ (e lo scalda): la camera lavora solo mentre c'e' chi guarda (un flusso aperto
    o una foto chiesta di recente) e si spegne dopo `inattiva_s` secondi senza nessuno. Con "sempre_accesa": true resta sempre accesa."""

    def __init__(self):
        self.lock = threading.Lock()
        self.client = 0
        self.ultimo = 0.0
        self.sempre = False
        self.inattiva_s = 10.0

    def apri(self):
        with self.lock:
            self.client += 1
            self.ultimo = time.monotonic()

    def chiudi(self):
        with self.lock:
            self.client = max(0, self.client - 1)
            self.ultimo = time.monotonic()

    def tocca(self):
        self.ultimo = time.monotonic()

    def serve(self):
        return self.sempre or self.client > 0 or time.monotonic() - self.ultimo < self.inattiva_s


DOMANDA = Domanda()


def _guardiano(p):
    """Spegne il programma della camera quando non serve piu' (il ciclo di lettura finisce da solo)."""
    while p.poll() is None:
        time.sleep(1.0)
        if not DOMANDA.serve():
            p.kill()
            return


def trova_webcam_usb():
    """Il dispositivo video di una webcam USB. Sul Pi /dev/video0 e' la camera CSI (unicam) e /dev/video10-31 sono i codec: la webcam e' un altro nodo.
    Si cerca prima il collegamento stabile di udev (/dev/v4l/by-id/usb-...-video-index0), poi l'elenco di v4l2-ctl. None se non c'e'."""
    import glob
    import os
    for p in sorted(glob.glob("/dev/v4l/by-id/*-video-index0")):
        if "usb" in os.path.basename(p).lower():
            return p
    exe = shutil.which("v4l2-ctl")
    if exe:
        try:
            out = subprocess.run([exe, "--list-devices"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        blocco_usb = False
        for riga in out.splitlines():
            if riga and not riga.startswith((" ", "\t")):
                blocco_usb = "usb" in riga.lower()
            elif blocco_usb and riga.strip().startswith("/dev/video"):
                return riga.strip()
    return None


def dispositivo_usb(c):
    d = c.get("dispositivo", "auto")
    if d in (None, "", "auto"):
        d = trova_webcam_usb()
    return d


def comando(c, ricodifica=False):
    """La riga di comando che produce MJPEG su stdout per la camera `c`, o None se non c'e' il programma necessario."""
    if c["sorgente"] == "usb":
        dev = dispositivo_usb(c)
        if not dev:
            log("ERRORE: nessuna webcam USB trovata (ls /dev/v4l/by-id; v4l2-ctl --list-devices) o 'dispositivo' non indicato")
            return None
        exe = shutil.which("ffmpeg")
        if not exe:
            log("ERRORE: ffmpeg non trovato (sudo apt install -y ffmpeg)")
            return None
        rot = int(c.get("rotazione") or 0) % 360
        cmd = [exe, "-hide_banner", "-loglevel", "error", "-f", "v4l2", "-framerate", str(c["fps"]), "-video_size", f"{c['larghezza']}x{c['altezza']}"]
        if not ricodifica and not rot:
            cmd += ["-input_format", "mjpeg", "-i", dev, "-c:v", "copy"]        # la webcam fa gia' l'MJPEG: nessuna CPU
        else:
            q = max(2, min(31, round(31 - int(c["qualita"]) * 0.29)))
            filtro = {90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}.get(rot)
            cmd += ["-i", dev] + (["-vf", filtro] if filtro else []) + ["-c:v", "mjpeg", "-q:v", str(q)]
        return cmd + ["-f", "mjpeg", "pipe:1"]
    exe = next((e for e in ("rpicam-vid", "libcamera-vid") if shutil.which(e)), None)
    if not exe:
        log("ERRORE: rpicam-vid non trovato (sudo apt install -y rpicam-apps)")
        return None
    cmd = [exe, "-t", "0", "-n", "--codec", "mjpeg", "--inline", "--width", str(c["larghezza"]),
           "--height", str(c["altezza"]), "--framerate", str(c["fps"]), "--quality", str(c["qualita"]), "-o", "-"]
    if c.get("rotazione"):
        cmd += ["--rotation", str(c["rotazione"])]
    return cmd


def _leggi_mjpeg(p):
    """Spezza lo stdout MJPEG di un programma in fotogrammi (da SOI a EOI) e li mette in FB. Ritorna quanti ne ha letti."""
    buf, n = b"", 0
    while True:
        chunk = p.stdout.read1(65536)
        if not chunk:
            return n
        buf += chunk
        while True:
            s = buf.find(SOI)
            if s < 0:
                buf = b""
                break
            e = buf.find(EOI, s + 2)
            if e < 0:
                buf = buf[s:]
                break
            FB.put(buf[s:e + 2])
            n += 1
            buf = buf[e + 2:]


def camera_finta_loop(c):
    """Fotogrammi di prova (nome della camera, ora, un quadrato che si muove): per provare tutto il resto senza la camera vera."""
    from PIL import Image, ImageDraw
    n, per = 0, 1.0 / max(1, int(c["fps"]))
    w, h = int(c["larghezza"]), int(c["altezza"])
    while True:
        while not DOMANDA.serve():
            time.sleep(0.2)
            with FB.cond:
                FB.frame = None
        t0 = time.monotonic()
        img = Image.new("RGB", (w, h), (30 + (n * 3) % 60, 40, 70))
        d = ImageDraw.Draw(img)
        x = (n * 7) % max(1, w - 60)
        d.rectangle([x, h // 2 - 30, x + 60, h // 2 + 30], fill=(255, 180, 40))
        d.text((10, 10), f"{c['nome']}  #{n}  {time.strftime('%H:%M:%S')}", fill=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=int(c["qualita"]))
        FB.put(buf.getvalue())
        n += 1
        time.sleep(max(0.0, per - (time.monotonic() - t0)))


def camera_loop(c):
    if c["sorgente"] == "finta":
        return camera_finta_loop(c)
    ricodifica = False
    while True:
        while not DOMANDA.serve():                        # nessuno guarda: camera spenta
            time.sleep(0.2)
        cmd = comando(c, ricodifica)
        if cmd is None:
            time.sleep(10)
            continue
        log("avvio:", " ".join(cmd))
        t0 = time.monotonic()
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=_guardiano, args=(p,), daemon=True).start()
        letti = 0
        try:
            letti = _leggi_mjpeg(p)
        finally:
            p.kill()
            p.wait()
        if letti == 0 and c["sorgente"] == "usb" and not ricodifica and time.monotonic() - t0 < 8:
            ricodifica = True                              # la webcam non da' MJPEG gia' pronto: la prossima volta ricodifico io
            log("la webcam non manda MJPEG diretto: riprovo ricodificando")
        if DOMANDA.serve():
            log("camera terminata, riavvio tra 2 s")
            time.sleep(2)
        else:
            log("camera spenta: nessuno guarda")
            with FB.cond:
                FB.frame = None                           # un'immagine vecchia non deve passare per fresca


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        _tara_socket(self.connection)                  # un PC sparito senza chiudere non deve tenere accesa la camera per sempre

    def do_GET(self):
        if self.path.startswith("/snapshot"):
            DOMANDA.tocca()                               # accende la camera se era spenta
            f = FB.frame
            if f is None:                                 # spenta o appena accesa: aspetto il primo fotogramma NUOVO
                f, _ = FB.wait_next(FB.seq, timeout=8)
            DOMANDA.tocca()
            if not f:
                self.send_error(503, "nessun frame")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(f)))
            self.end_headers()
            self.wfile.write(f)
        elif self.path.startswith("/stream"):
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            seq = -1
            DOMANDA.apri()
            try:
                while True:
                    f, seq = FB.wait_next(seq)
                    DOMANDA.tocca()
                    if f:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(f)).encode() + b"\r\n\r\n" + f + b"\r\n")
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                DOMANDA.chiudi()
        else:
            self.send_error(404)


def main():
    cams = camere(load_config())
    nome = sys.argv[1] if len(sys.argv) > 1 else next(iter(cams))
    if nome not in cams:
        log(f"ERRORE: la camera '{nome}' non esiste in config (ci sono: {', '.join(cams)})")
        sys.exit(2)
    c = cams[nome]
    DOMANDA.sempre = bool(c.get("sempre_accesa", False))
    DOMANDA.inattiva_s = float(c.get("inattiva_s", 10))
    threading.Thread(target=camera_loop, args=(c,), daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", c["porta"]), Handler)
    srv.daemon_threads = True
    log(f"camera '{nome}' ({c['sorgente']}): video su http://0.0.0.0:{c['porta']}/stream  ({c['larghezza']}x{c['altezza']} {c['fps']} fps)")
    srv.serve_forever()


if __name__ == "__main__":
    main()

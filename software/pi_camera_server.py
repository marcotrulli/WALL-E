#!/usr/bin/env python3
"""WALL-E - server camera per Raspberry Pi (solo libreria standard, leggero).

Avvia rpicam-vid/libcamera-vid in modalita' MJPEG, spezza lo stream in frame JPEG
e li serve via HTTP:
  /            pagina web con il video
  /stream      MJPEG (multipart/x-mixed-replace)
  /snapshot.jpg  ultimo frame
Uso: python3 pi_camera_server.py [--port 8080] [--width 640] [--height 480] [--fps 30]
"""
import argparse
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SOI, EOI = b"\xff\xd8", b"\xff\xd9"


class FrameBuffer:
    def __init__(self):
        self.cond = threading.Condition()
        self.frame = None
        self.seq = 0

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


def find_camera_cmd():
    for exe in ("rpicam-vid", "libcamera-vid"):
        if shutil.which(exe):
            return exe
    return None


def camera_loop(args):
    exe = find_camera_cmd()
    if not exe:
        print("ERRORE: rpicam-vid/libcamera-vid non trovato. "
              "Installa con: sudo apt install -y rpicam-apps", file=sys.stderr)
        return
    cmd = [exe, "-t", "0", "-n", "--codec", "mjpeg", "--inline",
           "--width", str(args.width), "--height", str(args.height),
           "--framerate", str(args.fps), "--quality", str(args.quality),
           "-o", "-"]
    if args.rotate:
        cmd += ["--rotation", str(args.rotate)]
    while True:
        print("Avvio camera:", " ".join(cmd), flush=True)
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        buf = b""
        try:
            while True:
                chunk = p.stdout.read1(65536)
                if not chunk:
                    break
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
                    buf = buf[e + 2:]
        finally:
            p.kill()
        print("Camera terminata, riavvio tra 2s...", flush=True)
        time.sleep(2)


PAGE = b"""<!doctype html><meta charset=utf-8><title>WALL-E camera</title>
<body style="margin:0;background:#111;color:#eee;font-family:sans-serif;text-align:center">
<h3>WALL-E - camera live</h3><img src="/stream" style="max-width:96vw;max-height:88vh"></body>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def setup(self):
        super().setup()
        import socket
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif self.path.startswith("/snapshot"):
            f, _ = FB.wait_next(-1)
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
            try:
                while True:
                    f, seq = FB.wait_next(seq)
                    if not f:
                        continue
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(f)).encode() + b"\r\n\r\n" + f + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--height", type=int, default=480)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--quality", type=int, default=70)
    ap.add_argument("--rotate", type=int, default=0, choices=[0, 180])
    args = ap.parse_args()
    threading.Thread(target=camera_loop, args=(args,), daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    srv.daemon_threads = True
    print(f"Server su http://0.0.0.0:{args.port}/", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

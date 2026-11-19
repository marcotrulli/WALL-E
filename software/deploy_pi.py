#!/usr/bin/env python3
"""Copia pi_camera_server.py sul Raspberry via SSH e lo avvia in background.
Uso: python deploy_pi.py [--stop]
Richiede: pip install paramiko
"""
import argparse
import os
import sys
import time

try:
    import paramiko
except ImportError:
    sys.exit("Manca paramiko: esegui  pip install paramiko")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "robot"))
from common import accesso_pi  # noqa: E402   robot/config/pi_accesso.json o WALLE_PI_IP / WALLE_PI_USER / WALLE_PI_PASS

_ACC = accesso_pi()
PI_IP, PI_USER, PI_PASS = _ACC["ip"], _ACC["utente"], _ACC["password"]
PORT = 8080


def run(ssh, cmd, show=True):
    _, out, err = ssh.exec_command(cmd)
    o, e = out.read().decode(), err.read().decode()
    if show and (o.strip() or e.strip()):
        print((o + e).strip())
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stop", action="store_true")
    ap.add_argument("--user", default=PI_USER)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--quality", type=int, default=70)
    args = ap.parse_args()

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    print(f"Connessione a {args.user}@{PI_IP} ...")
    ssh.connect(PI_IP, username=args.user, password=PI_PASS or None, timeout=10)

    run(ssh, "pkill -f pi_camera_server.py || true", show=False)
    if args.stop:
        print("Server fermato.")
        return

    sftp = ssh.open_sftp()
    sftp.put(os.path.join(HERE, "pi_camera_server.py"), "pi_camera_server.py")
    sftp.close()

    if not run(ssh, "which rpicam-vid libcamera-vid", show=False).strip():
        print("Installo rpicam-apps (serve sudo con la password del Pi)...")
        run(ssh, f"echo {PI_PASS} | sudo -S apt-get install -y rpicam-apps")

    run(ssh, f"nohup python3 pi_camera_server.py --port {PORT} --fps {args.fps} --width {args.width} --height {args.height} --quality {args.quality} > camera.log 2>&1 &")
    time.sleep(3)
    print("Log del Pi:")
    run(ssh, "tail -5 camera.log")
    print(f"\nFatto. Stream: http://{PI_IP}:{PORT}/   (usa viewer.py per la finestra)")


if __name__ == "__main__":
    main()
